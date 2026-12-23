"""Анонимное чтение чата Twitch через IRC для отслеживания упоминаний.

Отдельное WebSocket-соединение на аккаунт: подключаемся как justinfan,
запрашиваем теги и ищем ``@login`` в сообщениях. OAuth-токен не нужен,
поэтому IRC не создаёт дополнительных рисков для аккаунта.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import re
import time
from typing import Any, Callable

import aiohttp

from .net import websocket_kwargs

logger = logging.getLogger(__name__)

IRC_URL = "wss://irc-ws.chat.twitch.tv:443"
_JOIN_BATCH = 10
_JOIN_DELAY = 6.0

MentionCallback = Callable[[dict[str, Any]], None]

_PRIVMSG_RE = re.compile(
    r"^(?:@(?P<tags>[^ ]+) )?:(?P<user>[^! ]+)![^ ]+ PRIVMSG #(?P<channel>[^ ]+) :(?P<message>.*)$"
)


def _parse_tags(raw: str) -> dict[str, str]:
    tags: dict[str, str] = {}
    for part in raw.split(";"):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        tags[key] = value.replace("\\s", " ").replace("\\:", ";").replace("\\\\", "\\")
    return tags


class ChatWatcher:
    """Читает чат каналов аккаунта и сообщает об упоминаниях ``@login``."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        login: str,
        channels: list[str],
        on_mention: MentionCallback,
        *,
        account_id: str = "",
        proxy: str = "",
    ) -> None:
        self._session = session
        self._login = login.lower()
        self._channels = [name.lower() for name in dict.fromkeys(channels) if name]
        self._on_mention = on_mention
        self._account_id = account_id
        self._proxy_kwargs = websocket_kwargs(proxy)
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._mention_re = re.compile(rf"@{re.escape(self._login)}(?![\w])", re.IGNORECASE)
        self._last_mention: dict[str, float] = {}

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="chat-watcher")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _run(self) -> None:
        backoff = 2.0
        while not self._stop.is_set():
            try:
                started = time.monotonic()
                await self._connect_once()
                if self._stop.is_set():
                    break
                if time.monotonic() - started > 30.0:
                    backoff = 2.0
                raise ConnectionError("IRC закрыт сервером")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                if self._stop.is_set():
                    break
                logger.debug("Чат-IRC: соединение потеряно (%s); повтор через %.1f с", exc, backoff)
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                backoff = min(backoff * 2.0, 60.0)

    async def _connect_once(self) -> None:
        async with self._session.ws_connect(
            IRC_URL,
            heartbeat=None,
            autoping=True,
            timeout=aiohttp.ClientWSTimeout(ws_close=5.0),
            max_msg_size=2 * 1024 * 1024,
            **self._proxy_kwargs,
        ) as ws:
            await ws.send_str("CAP REQ :twitch.tv/tags twitch.tv/commands")
            await ws.send_str(f"NICK justinfan{random.randint(10000, 99999)}")
            joined = 0
            batches = [
                self._channels[start : start + _JOIN_BATCH]
                for start in range(0, len(self._channels), _JOIN_BATCH)
            ]
            for index, chunk in enumerate(batches):
                await ws.send_str("JOIN #" + ",#".join(chunk))
                joined += len(chunk)
                if index < len(batches) - 1:
                    await asyncio.sleep(_JOIN_DELAY)
            logger.info(
                "[CHAT] Читаю чат для @%s: каналов %d. Упоминания появятся в «Упоминаниях».",
                self._login,
                joined,
            )
            async for msg in ws:
                if self._stop.is_set():
                    break
                if msg.type == aiohttp.WSMsgType.TEXT:
                    for line in msg.data.split("\r\n"):
                        if line:
                            await self._handle_line(ws, line)
                elif msg.type in (
                    aiohttp.WSMsgType.CLOSE,
                    aiohttp.WSMsgType.CLOSING,
                    aiohttp.WSMsgType.CLOSED,
                ):
                    break
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    raise ConnectionError(f"IRC WebSocket: {ws.exception()}")

    async def _handle_line(self, ws: aiohttp.ClientWebSocketResponse, line: str) -> None:
        if line.startswith("PING"):
            await ws.send_str("PONG :tmi.twitch.tv")
            return
        if line.startswith("RECONNECT"):
            await ws.close()
            return
        match = _PRIVMSG_RE.match(line)
        if match is None:
            return
        tags = _parse_tags(match.group("tags") or "")
        message = match.group("message")
        login = match.group("user")
        mention = bool(self._mention_re.search(message))
        if not mention and self._login:
            reply_to = tags.get("reply-parent-user-login", "").lower()
            if reply_to == self._login:
                mention = True
        if not mention:
            return
        channel = tags.get("room-id", "")
        channel_login = match.group("channel").lower()
        ts = tags.get("tmi-sent-ts")
        try:
            when = int(ts) / 1000.0 if ts else time.time()
        except ValueError:
            when = time.time()
        key = f"{login}:{channel_login}:{message[:80]}"
        last = self._last_mention.get(key, 0.0)
        if when - last < 2.0:
            return
        self._last_mention[key] = when
        self._on_mention(
            {
                "type": "mention",
                "account_id": self._account_id,
                "login": login,
                "display_name": tags.get("display-name") or login,
                "channel": channel_login,
                "channel_id": channel,
                "message": message,
                "ts": when,
            }
        )


__all__ = ["ChatWatcher"]
