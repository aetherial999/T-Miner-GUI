"""Клиент Twitch PubSub (wss://pubsub-edge.twitch.tv/v1).

Поддерживает LISTEN для публичных и OAuth-тем, PING/PONG, RECONNECT,
шардирование тем по нескольким WebSocket-соединениям и работу через прокси.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import logging
import random
import secrets
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import aiohttp

from .constants import PUBSUB_URL
from .net import is_network_error, network_error_label, websocket_kwargs

logger = logging.getLogger(__name__)


def _short_error(exc: BaseException) -> str:
    """Короткая причина для журнала: у сетевых сбоев — без WinError-шума."""
    if is_network_error(exc):
        return network_error_label(exc)
    return str(exc)

PING_INTERVAL_RANGE = (24.0, 30.0)
PONG_TIMEOUT = 10.0

TopicCallback = Callable[[str, dict[str, Any]], Any]


def community_points_user_topic(user_id: str) -> str:
    return f"community-points-user-v1.{user_id}"


def community_points_channel_topic(channel_id: str) -> str:
    return f"community-points-channel-v1.{channel_id}"


def video_playback_topic(channel_id: str) -> str:
    return f"video-playback-by-id.{channel_id}"


def predictions_channel_topic(channel_id: str) -> str:
    return f"predictions-channel-v1.{channel_id}"


def predictions_user_topic(user_id: str) -> str:
    return f"predictions-user-v1.{user_id}"


def raid_topic(channel_id: str) -> str:
    return f"raid.{channel_id}"


@dataclass(frozen=True)
class Subscription:
    name: str
    auth: bool = False


class PubSubClient:
    """Одно WebSocket-соединение со своим набором тем."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        token: str,
        subscriptions: list[Subscription],
        on_message: TopicCallback,
        *,
        proxy: str = "",
        shard_index: int = 0,
        shard_count: int = 1,
        ping_interval: tuple[float, float] = PING_INTERVAL_RANGE,
        pong_timeout: float = PONG_TIMEOUT,
    ) -> None:
        self._session = session
        self._token = token
        self._subscriptions = subscriptions
        self._on_message = on_message
        self._proxy_kwargs = websocket_kwargs(proxy)
        self.shard_index = shard_index
        self.shard_count = shard_count
        self._ping_interval = ping_interval
        self._pong_timeout = pong_timeout
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._pong_event = asyncio.Event()
        self._pending_nonces: dict[str, str] = {}
        self._callback_tasks: set[asyncio.Task[Any]] = set()
        self._ever_connected = False

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name=f"pubsub-{self.shard_index}")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        for task in list(self._callback_tasks):
            task.cancel()
        if self._callback_tasks:
            await asyncio.gather(*self._callback_tasks, return_exceptions=True)

    async def _sleep_or_stop(self, seconds: float) -> None:
        if self._stop.is_set():
            return
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._stop.wait(), timeout=max(0.0, seconds))

    async def _run(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            try:
                started = time.monotonic()
                server_reconnect = await self._connect_once()
                duration = time.monotonic() - started
                if self._stop.is_set():
                    break
                if server_reconnect:
                    backoff = 1.0
                    await self._sleep_or_stop(0.5 + random.random() * 0.5)
                    continue
                if duration > 30.0:
                    backoff = 1.0
                raise ConnectionError("WebSocket закрыт сервером")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                if self._stop.is_set():
                    break
                logger.warning(
                    "PubSub #%d/%d: соединение потеряно (%s); переподключение через ~%.1f с",
                    self.shard_index + 1,
                    self.shard_count,
                    _short_error(exc),
                    backoff,
                )
                await self._sleep_or_stop(backoff + random.uniform(0.0, 1.0))
                backoff = min(backoff * 2.0, 60.0)

    async def _connect_once(self) -> bool:
        """Одно подключение. True — сервер сам попросил RECONNECT."""
        ws_timeout = aiohttp.ClientWSTimeout(ws_close=5.0)
        self._pending_nonces = {}
        async with self._session.ws_connect(
            PUBSUB_URL,
            heartbeat=None,
            autoping=True,
            timeout=ws_timeout,
            max_msg_size=4 * 1024 * 1024,
            **self._proxy_kwargs,
        ) as ws:
            server_reconnect = False
            self._pong_event = asyncio.Event()
            await self._send_listens(ws)

            if self._ever_connected:
                logger.debug(
                    "PubSub #%d/%d: переподключение установлено (%d тем)",
                    self.shard_index + 1,
                    self.shard_count,
                    len(self._subscriptions),
                )
            else:
                self._ever_connected = True
                logger.info(
                    "PubSub #%d/%d: подключён (%d тем)",
                    self.shard_index + 1,
                    self.shard_count,
                    len(self._subscriptions),
                )

            pinger = asyncio.create_task(self._pinger(ws), name=f"pubsub-ping-{self.shard_index}")
            try:
                async for msg in ws:
                    if self._stop.is_set():
                        break
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        if not self._handle_text(msg.data):
                            server_reconnect = True
                            await ws.close()
                            break
                    elif msg.type == aiohttp.WSMsgType.BINARY:
                        continue
                    elif msg.type in (
                        aiohttp.WSMsgType.CLOSE,
                        aiohttp.WSMsgType.CLOSING,
                        aiohttp.WSMsgType.CLOSED,
                    ):
                        break
                    elif msg.type == aiohttp.WSMsgType.ERROR:
                        raise ConnectionError(f"ошибка WebSocket: {ws.exception()}")
            finally:
                pinger.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await pinger
                self._pending_nonces = {}
            return server_reconnect

    async def _send_listens(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        public = [s.name for s in self._subscriptions if not s.auth]
        auth = [s.name for s in self._subscriptions if s.auth]

        if public:
            nonce = secrets.token_urlsafe(16)
            self._pending_nonces[nonce] = f"public x{len(public)}"
            await ws.send_json({"type": "LISTEN", "nonce": nonce, "data": {"topics": public}})
        if auth:
            nonce = secrets.token_urlsafe(16)
            self._pending_nonces[nonce] = f"auth x{len(auth)}"
            await ws.send_json(
                {
                    "type": "LISTEN",
                    "nonce": nonce,
                    "data": {"topics": auth, "auth_token": self._token},
                }
            )

    async def _pinger(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        try:
            while True:
                await asyncio.sleep(random.uniform(*self._ping_interval))
                self._pong_event.clear()
                await ws.send_json({"type": "PING"})
                try:
                    await asyncio.wait_for(self._pong_event.wait(), timeout=self._pong_timeout)
                except asyncio.TimeoutError:
                    logger.warning(
                        "PubSub #%d/%d: не получен PONG за %.0f с — переподключаюсь",
                        self.shard_index + 1,
                        self.shard_count,
                        self._pong_timeout,
                    )
                    await ws.close()
                    return
        except asyncio.CancelledError:
            raise
        except Exception:  # соединение закрывается — просто выходим
            return

    def _callback_done(self, task: asyncio.Task[Any]) -> None:
        self._callback_tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.error("Ошибка асинхронного обработчика PubSub: %s", exc)

    def _handle_text(self, raw: str) -> bool:
        """Обрабатывает текстовый кадр. False — нужно переподключиться (RECONNECT)."""
        try:
            data = json.loads(raw)
        except ValueError:
            logger.debug("PubSub #%d: не-JSON кадр: %s", self.shard_index + 1, raw[:200])
            return True
        if not isinstance(data, dict):
            return True

        mtype = data.get("type")
        if mtype == "PONG":
            self._pong_event.set()
            return True
        if mtype == "RECONNECT":
            logger.info("PubSub #%d/%d: сервер просит переподключиться", self.shard_index + 1, self.shard_count)
            return False
        if mtype == "RESPONSE":
            nonce = data.get("nonce")
            label = self._pending_nonces.pop(nonce, "?") if isinstance(nonce, str) else "?"
            error = data.get("error")
            if not error and isinstance(data.get("data"), dict):
                error = data["data"].get("error")
            if error:
                logger.error(
                    "PubSub #%d/%d: ошибка подписки [%s]: %s",
                    self.shard_index + 1,
                    self.shard_count,
                    label,
                    error,
                )
                if error == "ERR_BADAUTH":
                    logger.error(
                        "PubSub отклонил OAuth-токен (ERR_BADAUTH). События claim-available "
                        "недоступны; бонусы продолжат проверяться периодическим опросом."
                    )
            else:
                logger.debug(
                    "PubSub #%d/%d: подписка [%s] подтверждена",
                    self.shard_index + 1,
                    self.shard_count,
                    label,
                )
            return True
        if mtype == "MESSAGE":
            payload = data.get("data")
            if not isinstance(payload, dict):
                return True
            topic = payload.get("topic")
            message = payload.get("message")
            if not isinstance(topic, str) or message is None:
                return True
            try:
                parsed = json.loads(message) if isinstance(message, str) else message
            except ValueError:
                logger.debug("PubSub #%d: не-JSON message в теме %s", self.shard_index + 1, topic)
                return True
            if not isinstance(parsed, dict):
                return True
            try:
                result = self._on_message(topic, parsed)
            except Exception:  # noqa: BLE001
                logger.exception("Ошибка обработчика PubSub для темы %s", topic)
                return True
            if inspect.isawaitable(result):
                task = asyncio.create_task(result)  # type: ignore[arg-type]
                self._callback_tasks.add(task)
                task.add_done_callback(self._callback_done)
            return True

        logger.debug("PubSub #%d: неизвестный тип сообщения %r", self.shard_index + 1, mtype)
        return True


class PubSubManager:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        token: str,
        subscriptions: list[Subscription],
        on_message: TopicCallback,
        *,
        proxy: str = "",
        max_topics_per_connection: int = 40,
    ) -> None:
        max_topics = max(1, min(50, int(max_topics_per_connection)))
        dedup: dict[str, Subscription] = {}
        for sub in subscriptions:
            existing = dedup.get(sub.name)
            if existing is None or (sub.auth and not existing.auth):
                dedup[sub.name] = sub
        unique = list(dedup.values())
        chunks = [unique[i : i + max_topics] for i in range(0, len(unique), max_topics)] or [[]]
        shard_count = len(chunks)
        self.clients: list[PubSubClient] = [
            PubSubClient(
                session,
                token,
                chunk,
                on_message,
                proxy=proxy,
                shard_index=index,
                shard_count=shard_count,
            )
            for index, chunk in enumerate(chunks)
        ]

    def start(self) -> None:
        for client in self.clients:
            client.start()

    async def stop(self) -> None:
        await asyncio.gather(*(client.stop() for client in self.clients), return_exceptions=True)


__all__ = [
    "PUBSUB_URL",
    "PubSubClient",
    "PubSubManager",
    "Subscription",
    "community_points_channel_topic",
    "community_points_user_topic",
    "predictions_channel_topic",
    "predictions_user_topic",
    "raid_topic",
    "video_playback_topic",
]
