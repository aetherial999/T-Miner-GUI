"""Движок майнера: аккаунты, каналы, прокси аккаунта, бонусы и симуляция просмотра.

Движок работает в отдельном потоке со своим asyncio-loop и общается с GUI
через потокобезопасный callback ``emit`` (словари событий).

Ключевое отличие от «паузы на 10 минут»: при ошибке integrity-check пауза
действует только на конкретный канал и растёт экспоненциально (20 → 40 → 80 …
до 180 секунд). После нескольких неудач автоматически создаётся новая
веб-сессия (device id) и обновляется Client-Version, после чего попытки
продолжаются. Остальные каналы при этом работают без остановки.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import queue
import random
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .chat import ChatWatcher
from .config_store import ConfigError
from .gql import (
    AuthError,
    ChannelInfo,
    ClaimOutcome,
    ClientOptions,
    GraphQLError,
    IntegrityChallengeError,
    RateLimitError,
    TwitchError,
    TwitchGQL,
)
from .history import HistoryStore
from .models import (
    ACTIVE_ACTIONS,
    ACTION_TITLES,
    AccountConfig,
    AppConfig,
    AppSettings,
    ChannelConfig,
    display_proxy,
    resolve_action,
)
from .net import is_network_error, network_error_label
from .paths import states_dir
from .pubsub import (
    PubSubManager,
    Subscription,
    community_points_user_topic,
    predictions_channel_topic,
    predictions_user_topic,
    raid_topic,
    video_playback_topic,
)
from .spade import SpadeContext, WatchSession
from .state import SessionState, load_session_state, rotate_device, save_session_state

logger = logging.getLogger("miner.engine")
event_logger = logger


def _error_text(exc: BaseException) -> str:
    """Короткий текст ошибки для журнала: сетевые сбои — без WinError-шума."""
    if is_network_error(exc):
        return f"потеряно соединение с Twitch ({network_error_label(exc)})"
    return str(exc)

_TERMINAL_CLAIM_ERRORS = {
    "CLAIM_ALREADY_CLAIMED",
    "CLAIM_NOT_FOUND",
    "CLAIM_EXPIRED",
    "CLAIM_UNAVAILABLE",
    "INVALID_CLAIM_ID",
    "NOT_ELIGIBLE",
    "NOT_FOUND",
}

_TERMINAL_DROP_CLAIM_ERRORS = {
    "DROP_INSTANCE_ALREADY_CLAIMED",
    "DROP_INSTANCE_NOT_FOUND",
}


# ---------------------------------------------------------------------------
# Состояния
# ---------------------------------------------------------------------------


@dataclass
class ClaimGuard:
    """Экспоненциальная пауза только для одного канала."""

    failures: int = 0
    next_attempt_at: float = 0.0
    last_error: str = ""
    last_error_at: float = 0.0

    def ready(self) -> bool:
        return time.time() >= self.next_attempt_at

    def retry_in(self) -> float:
        return max(0.0, self.next_attempt_at - time.time())

    def fail(self, settings: AppSettings, reason: str, *, base_override: float | None = None) -> float:
        self.failures += 1
        base = base_override if base_override is not None else settings.claim_backoff_base
        delay = min(settings.claim_backoff_max, base * (2 ** min(self.failures - 1, 10)))
        delay = min(settings.claim_backoff_max, delay * random.uniform(0.85, 1.15))
        delay = max(1.0, delay)
        self.next_attempt_at = time.time() + delay
        self.last_error = reason
        self.last_error_at = time.time()
        return delay

    def reset(self) -> None:
        self.failures = 0
        self.next_attempt_at = 0.0
        self.last_error = ""


class ChannelRuntime:
    def __init__(self, config: ChannelConfig, account: "AccountRuntime") -> None:
        self.config = config
        self.account = account
        self.login = config.login
        self.channel_id: str = ""
        self.display_name: str = config.login
        self.live = False
        self.stream_id: str | None = None
        self.viewers: int | None = None
        self.game_id: str | None = None
        self.game_name: str | None = None
        self.broadcaster_software: str | None = None
        self.avatar_url: str = config.avatar_url

        self.balance: int | None = None
        self.points_available: bool | None = None
        self.available_claim_id: str | None = None
        self.points_unavailable_logged = False
        self.balance_reported = False

        self.claim_guard = ClaimGuard()
        self.claim_lock = asyncio.Lock()
        self.successful_claim_ids: deque[str] = deque(maxlen=100)
        self.claim_error: str = ""

        self.watching = False
        self.watch_minutes = 0
        self.minutes_sent = 0

        self.joined_raids: deque[str] = deque(maxlen=50)
        self.raid_integrity_warned = False

        self.last_status_at: float = 0.0
        self.last_points_at: float = 0.0
        self.last_error: str = ""
        self.not_found = False
        self.followed: bool | None = None
        self.subscribed: bool | None = None
        self.drops_available: bool | None = None

        self.refresh_event = asyncio.Event()

    @property
    def enabled(self) -> bool:
        return self.config.enabled

    def action_enabled(self, action: str) -> bool:
        return resolve_action(
            self.config, self.account.config, self.account.settings, action
        )

    @property
    def claim_enabled(self) -> bool:
        return self.action_enabled("claim")

    @property
    def watch_enabled(self) -> bool:
        return self.action_enabled("watch")

    @property
    def predictions_enabled(self) -> bool:
        return self.action_enabled("predictions")

    @property
    def raids_enabled(self) -> bool:
        return self.action_enabled("raids")

    @property
    def drops_enabled(self) -> bool:
        return self.action_enabled("drops")

    @property
    def drops_active(self) -> bool:
        """Канал включён, дропсы разрешены и на канале есть активные кампании."""
        return bool(self.enabled and self.drops_enabled and self.drops_available)

    def snapshot(self) -> dict[str, Any]:
        return {
            "type": "channel",
            "account_id": self.account.config.id,
            "login": self.login,
            "display_name": self.display_name,
            "channel_id": self.channel_id,
            "avatar_url": self.avatar_url,
            "enabled": self.enabled,
            "priority": self.config.priority,
            "claim_enabled": self.claim_enabled,
            "watch_enabled": self.watch_enabled,
            "predictions_enabled": self.predictions_enabled,
            "raids_enabled": self.raids_enabled,
            "drops_enabled": self.drops_enabled,
            "drops_available": self.drops_available,
            "live": self.live,
            "stream_id": self.stream_id,
            "viewers": self.viewers,
            "game": self.game_name or "",
            "balance": self.balance,
            "points_available": self.points_available,
            "claim_available": bool(self.available_claim_id),
            "claim_retry_in": round(self.claim_guard.retry_in(), 1),
            "claim_next_at": self.claim_guard.next_attempt_at,
            "claim_failures": self.claim_guard.failures,
            "claim_error": self.claim_error,
            "watching": self.watching,
            "watch_minutes": self.watch_minutes,
            "not_found": self.not_found,
            "followed": self.followed,
            "subscribed": self.subscribed,
            "last_error": self.last_error,
            "last_points_at": self.last_points_at,
        }


@dataclass
class WatchSlot:
    """Одна активная сессия просмотра внутри аккаунта."""

    channel: ChannelRuntime
    session: WatchSession
    stream_id: str
    next_minute_at: float
    rotate_at: float
    minutes_logged: int = 0


# ---------------------------------------------------------------------------
# Аккаунт
# ---------------------------------------------------------------------------


class AccountRuntime:
    def __init__(
        self,
        config: AccountConfig,
        settings: AppSettings,
        emit: Callable[[dict[str, Any]], None],
    ) -> None:
        self.config = config
        self.settings = settings
        self._emit = emit
        self.log = logging.getLogger(f"miner.account.{config.id}")
        # Прокси задаётся только на уровне аккаунта и общий для всех его каналов.
        self._proxy: str = config.proxy or ""

        self.state_dir: Path = states_dir() / config.id
        self.state: SessionState = load_session_state(self.state_dir)
        self.clients: dict[str, TwitchGQL] = {}
        self._client_locks: dict[str, asyncio.Lock] = {}
        self.channels: dict[str, ChannelRuntime] = {}
        self.by_channel_id: dict[str, ChannelRuntime] = {}
        self.user: dict[str, str] = {}
        self.status = "offline"
        self.status_message = ""
        self.pubsubs: list[PubSubManager] = []
        self._chat: ChatWatcher | None = None
        self._predictions: dict[str, dict[str, Any]] = {}
        self._prediction_bets: set[str] = set()
        self._prediction_logins: dict[str, str] = {}
        self._prediction_tasks: set[asyncio.Task[Any]] = set()
        self.history = HistoryStore(config.id)
        self._claimed_drop_instances: deque[str] = deque(maxlen=200)
        self._drop_claim_failed_at: dict[str, float] = {}
        self._drop_names: dict[str, str] = {}
        self._drops_wake = asyncio.Event()
        self._watch_restarts: set[str] = set()

        self._stop = asyncio.Event()
        self._watch_wake = asyncio.Event()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._last_device_rotation = 0.0
        self._inflight_refresh: set[str] = set()

        self.stats: dict[str, Any] = {
            "claims": 0,
            "points_claimed": 0,
            "points_observed": 0,
            "watch_minutes": 0,
            "watch_sessions": 0,
            "raids": 0,
            "raid_points": 0,
            "errors": 0,
            "started_at": 0.0,
        }

    # --- утилиты -----------------------------------------------------------

    def emit(self, event: dict[str, Any]) -> None:
        try:
            self._emit(event)
        except Exception:  # noqa: BLE001 - интерфейс не должен ронять движок
            pass

    def set_status(self, status: str, message: str = "") -> None:
        self.status = status
        self.status_message = message
        self.emit(
            {
                "type": "account",
                "account_id": self.config.id,
                "status": status,
                "message": message,
                "user": dict(self.user),
                "stats": dict(self.stats),
            }
        )

    def emit_channel(self, ch: ChannelRuntime) -> None:
        self.emit(ch.snapshot())

    def _spawn(self, coro: Any, name: str) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro, name=f"{self.config.id}:{name}")
        self._tasks.add(task)

        def _done(t: asyncio.Task[Any]) -> None:
            self._tasks.discard(t)
            if t.cancelled():
                return
            exc = t.exception()
            if exc is not None:
                self.stats["errors"] += 1
                self.log.error(
                    "Фоновая задача %s завершилась с ошибкой: %s",
                    name,
                    _error_text(exc),
                    exc_info=True,
                )

        task.add_done_callback(_done)
        return task

    async def _sleep_or_stop(self, seconds: float) -> bool:
        """Ждёт seconds или остановки. True — остановка."""
        if self._stop.is_set():
            return True
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=max(0.0, seconds))
            return True
        except asyncio.TimeoutError:
            return False

    async def _wait_watch(self, timeout: float) -> None:
        if self._stop.is_set():
            return
        wake = asyncio.create_task(self._watch_wake.wait())
        stop = asyncio.create_task(self._stop.wait())
        try:
            await asyncio.wait(
                {wake, stop}, timeout=max(0.0, timeout), return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            for task in (wake, stop):
                if not task.done():
                    task.cancel()
            await asyncio.gather(wake, stop, return_exceptions=True)

    # --- клиенты -----------------------------------------------------------

    async def client_for(self, proxy: str) -> TwitchGQL:
        key = proxy or ""
        lock = self._client_locks.setdefault(key, asyncio.Lock())
        async with lock:
            client = self.clients.get(key)
            if client is None:
                client = TwitchGQL(
                    ClientOptions(
                        token=self.config.token,
                        client_id=self.config.effective_client_id(self.settings.client_id),
                        client_version=self.settings.client_version or None,
                        proxy=key,
                        language=self.settings.language,
                    ),
                    self.state,
                    state_dir=self.state_dir,
                    label=f"{self.config.name}:{key or 'direct'}",
                )
                self.clients[key] = client
            if not client.is_open:
                await client.open()
            return client

    async def close_clients(self) -> None:
        await asyncio.gather(*(client.close() for client in self.clients.values()), return_exceptions=True)
        self.clients.clear()

    # --- запуск / остановка ------------------------------------------------

    async def run(self) -> None:
        self.stats["started_at"] = time.time()
        self.history.begin_session(self.stats["started_at"])
        retry_delay = 5.0
        started = False
        while not self._stop.is_set():
            try:
                await self._start()
                started = True
                break
            except AuthError as exc:
                self.status = "auth_error"
                self.status_message = str(exc)
                self.log.error("Ошибка авторизации: %s", exc)
                self.set_status("auth_error", str(exc))
                self.emit({"type": "account", "account_id": self.config.id, "status": "auth_error", "message": str(exc)})
                await self.close_clients()
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                if is_network_error(exc) and not self.channels:
                    # Обрыв соединения на старте: одна понятная строка в журнал
                    # (traceback — только в файл или при уровне DEBUG) и повтор.
                    self.stats["errors"] += 1
                    self.log.error(
                        "[ОШИБКА] Потеряно соединение с Twitch (%s). "
                        "Переподключение через %d с…",
                        network_error_label(exc),
                        int(retry_delay),
                        exc_info=True,
                    )
                    self.set_status(
                        "starting", "Потеряно соединение с Twitch — переподключение…"
                    )
                    await self.close_clients()
                    if await self._sleep_or_stop(retry_delay):
                        break
                    retry_delay = min(30.0, retry_delay * 2)
                    continue
                self.status = "error"
                self.status_message = str(exc)
                self.stats["errors"] += 1
                if is_network_error(exc):
                    self.log.error(
                        "[ОШИБКА] Потеряно соединение с Twitch (%s).",
                        network_error_label(exc),
                        exc_info=True,
                    )
                else:
                    self.log.error(
                        "Не удалось запустить аккаунт: %s", exc, exc_info=True
                    )
                self.set_status("error", self.status_message)
                await self.close_clients()
                return
        if not started:
            self.set_status("offline", "Остановлен")
            await self.close_clients()
            return

        self.set_status("running", "Майнер работает")
        try:
            await self._stop.wait()
        finally:
            await self._shutdown()

    async def stop(self) -> None:
        self._stop.set()

    async def _start(self) -> None:
        self.log.info("Подключаюсь к Twitch…")
        default = await self.client_for(self._proxy)
        self.user = await default.fetch_current_user()
        self.log.info(
            "Аккаунт: %s (@%s, id %s)",
            self.user.get("display_name") or self.user.get("login"),
            self.user.get("login"),
            self.user.get("id"),
        )
        if self.config.auth_type != "tv":
            self.log.warning(
                "Режим «Токен из браузера»: работают баланс, статусы, просмотр и пассивные "
                "баллы за просмотр. Бонусы, прогнозы, рейды и дропсы Twitch отклоняет (integrity-check). "
                "Чтобы работало всё — откройте аккаунт и нажмите «Войти через Twitch (код)»."
            )
        self.emit(
            {
                "type": "account",
                "account_id": self.config.id,
                "status": "online",
                "message": "Токен действителен",
                "user": dict(self.user),
            }
        )

        for ch_cfg in self.config.channels:
            ch = ChannelRuntime(ch_cfg, self)
            self.channels[ch.login] = ch
            self.emit_channel(ch)

        await self.refresh_status(announce_initial=True)
        self._start_pubsub()
        self._start_chat()
        self._spawn(self._follows_loop(), "follows-loop")
        self._spawn(self._drops_loop(), "drops-loop")
        self._spawn(self._drop_inventory_loop(), "drops-inventory-loop")
        await self._initial_points()

        self._spawn(self._status_loop(), "status-loop")
        for ch in self.channels.values():
            if ch.enabled:
                self._spawn(self._channel_loop(ch), f"points:{ch.login}")
        if any(
            ch.enabled and (ch.watch_enabled or ch.drops_enabled)
            for ch in self.channels.values()
        ):
            self._spawn(self._watch_loop(), "watch-loop")

        live_count = sum(1 for ch in self.channels.values() if ch.live)
        enabled_channels = [ch for ch in self.channels.values() if ch.enabled]
        action_counts = {
            action: sum(1 for ch in enabled_channels if ch.action_enabled(action))
            for action in ACTIVE_ACTIONS
        }
        total_enabled = max(1, len(enabled_channels))
        self.log.info(
            "Готово: каналов %d, в эфире %d. Прокси: %s. Действия: %s. "
            "Опрос=%s с, пауза при ошибке=%s–%s с.",
            len(self.channels),
            live_count,
            display_proxy(self._proxy) if self._proxy else "без прокси",
            ", ".join(
                f"{ACTION_TITLES[action].lower()} {action_counts[action]}/{total_enabled}"
                for action in ACTIVE_ACTIONS
            ),
            f"{self.settings.points_poll_seconds:g}",
            f"{self.settings.claim_backoff_base:g}",
            f"{self.settings.claim_backoff_max:g}",
        )

    async def _shutdown(self) -> None:
        self._stop.set()
        current = asyncio.current_task()
        tasks = [task for task in self._tasks if task is not current and not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        for manager in self.pubsubs:
            await manager.stop()
        self.pubsubs.clear()

        if self._chat is not None:
            await self._chat.stop()
            self._chat = None

        for task in list(self._prediction_tasks):
            task.cancel()
        if self._prediction_tasks:
            await asyncio.gather(*self._prediction_tasks, return_exceptions=True)
        self._prediction_tasks.clear()

        for ch in self.channels.values():
            if ch.watching:
                ch.watching = False
                self.emit_channel(ch)
        await self.close_clients()
        save_session_state(self.state, self.state_dir)
        self.set_status("offline", "Остановлен")
        self.log.info(
            "Остановлено. Бонусов: %d на %d очков; рейдов: %d (+%d очков); "
            "замечено по PubSub: +%d; watch-минут: %d.",
            int(self.stats["claims"]),
            int(self.stats["points_claimed"]),
            int(self.stats["raids"]),
            int(self.stats["raid_points"]),
            int(self.stats["points_observed"]),
            int(self.stats["watch_minutes"]),
        )

    # --- статусы -----------------------------------------------------------

    async def refresh_status(self, *, announce_initial: bool = False) -> None:
        channels = [ch for ch in self.channels.values() if ch.enabled]
        if not channels:
            return
        logins = [ch.login for ch in channels]
        try:
            client = await self.client_for(self._proxy)
            infos = await client.fetch_channels(logins)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            for ch in channels:
                ch.last_error = str(exc)
                self.emit_channel(ch)
            self.log.warning(
                "Не удалось обновить статусы (%s): %s",
                display_proxy(self._proxy) if self._proxy else "без прокси",
                _error_text(exc),
            )
            return
        for ch in channels:
            info = infos.get(ch.login)
            if info is None:
                ch.not_found = True
                ch.last_error = "канал не найден в Twitch"
                ch.live = False
                ch.stream_id = None
                if not ch.channel_id:
                    self.log.warning("Канал %s не найден в Twitch — проверьте логин", ch.login)
                self.emit_channel(ch)
                continue
            ch.not_found = False
            ch.last_error = ""
            self._apply_info(ch, info, announce=not announce_initial)
            ch.last_status_at = time.time()
            self.emit_channel(ch)

    def _apply_info(self, ch: ChannelRuntime, info: ChannelInfo, *, announce: bool) -> None:
        was_live = ch.live
        old_stream_id = ch.stream_id
        ch.display_name = info.display_name or ch.login
        ch.channel_id = info.user_id
        if info.avatar_url:
            ch.avatar_url = info.avatar_url
        ch.live = info.live
        if info.live:
            ch.stream_id = info.stream_id
            ch.viewers = info.viewers
            ch.game_id = info.game_id
            ch.game_name = info.game_name
            ch.broadcaster_software = info.broadcaster_software
            if not was_live or old_stream_id != info.stream_id:
                ch.drops_available = None
                self._drops_wake.set()
        else:
            ch.stream_id = None
            ch.viewers = None
            ch.game_id = None
            ch.game_name = None
            ch.broadcaster_software = None
            ch.drops_available = False
        self.by_channel_id[ch.channel_id] = ch

        if not announce:
            return
        if not was_live and ch.live:
            self.log.info(
                "[LIVE] %s (%s): %s, зрителей: %s",
                ch.display_name,
                ch.login,
                ch.game_name or "категория не указана",
                ch.viewers if ch.viewers is not None else "?",
            )
            self._watch_wake.set()
        elif was_live and not ch.live:
            self.log.info("[OFFLINE] %s (%s) завершил трансляцию", ch.display_name, ch.login)
            self._watch_wake.set()
        elif was_live and ch.live and old_stream_id != ch.stream_id:
            self.log.info(
                "[LIVE] %s (%s) перезапустил трансляцию", ch.display_name, ch.login
            )
            self._watch_wake.set()

    async def _follows_loop(self) -> None:
        while not self._stop.is_set():
            await self._refresh_follows()
            if await self._sleep_or_stop(600.0):
                break

    async def _refresh_follows(self) -> None:
        """Обновляет отметки «отслеживается» (Following) у каналов аккаунта."""
        try:
            client = await self.client_for(self._proxy)
            followed = await client.fetch_followed_logins()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - статус не критичен для майнинга
            self.log.debug("Не удалось получить список отслеживаемых каналов: %s", exc)
            return
        if followed is None:
            return
        for ch in self.channels.values():
            ch.followed = ch.login.lower() in followed
            self.emit_channel(ch)

    # --- Twitch Drops ------------------------------------------------------

    def _any_drops_enabled(self) -> bool:
        return any(
            ch.enabled and ch.drops_enabled for ch in self.channels.values()
        )

    async def _drops_loop(self) -> None:
        interval = max(
            60.0,
            min(300.0, float(self.settings.status_poll_seconds or 120.0)),
        )
        while not self._stop.is_set():
            await self._refresh_drops()
            self._drops_wake.clear()
            wake = asyncio.create_task(self._drops_wake.wait())
            stop = asyncio.create_task(self._stop.wait())
            try:
                await asyncio.wait(
                    {wake, stop},
                    timeout=interval,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                for task in (wake, stop):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(wake, stop, return_exceptions=True)

    async def _refresh_drops(self) -> None:
        channels = [
            ch
            for ch in self.channels.values()
            if ch.enabled and ch.channel_id and ch.live
        ]
        if not channels:
            return
        semaphore = asyncio.Semaphore(3)

        async def one(ch: ChannelRuntime) -> None:
            async with semaphore:
                try:
                    client = await self.client_for(self._proxy)
                    available = await client.fetch_channel_drops(ch.channel_id)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - не критично для майнинга
                    self.log.debug(
                        "Не удалось проверить Twitch Drops для %s: %s", ch.login, exc
                    )
                    return
                previous = ch.drops_available
                value = None if available is None else bool(available)
                ch.drops_available = value
                if value != previous:
                    if value:
                        self.log.info(
                            "[DROPS] %s: на канале доступны Twitch Drops",
                            ch.display_name or ch.login,
                        )
                    self.emit_channel(ch)
                    self._watch_wake.set()
                await self._sleep_or_stop(0.1)

        await asyncio.gather(*(one(ch) for ch in channels))

    async def _drop_inventory_loop(self) -> None:
        while not self._stop.is_set():
            if self._any_drops_enabled():
                await self._sync_drop_inventory()
            if await self._sleep_or_stop(60.0):
                break

    async def _sync_drop_inventory(self) -> None:
        if not self._any_drops_enabled():
            return
        try:
            client = await self.client_for(self._proxy)
            rewards = await client.fetch_drop_inventory()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - инвентарь обновится позже
            self.log.debug("Не удалось обновить инвентарь дропсов: %s", exc)
            return
        for reward in rewards:
            if reward.name:
                if reward.drop_id:
                    self._drop_names[reward.drop_id] = reward.name
                if reward.instance_id:
                    self._drop_names[reward.instance_id] = reward.name
            if reward.instance_id and not reward.claimed:
                await self._try_claim_drop(
                    reward.instance_id,
                    drop_name=reward.name,
                    drop_id=reward.drop_id,
                    campaign=reward.campaign,
                    game=reward.game,
                )

    def _remember_claimed_drop(self, instance_id: str) -> None:
        if instance_id not in self._claimed_drop_instances:
            self._claimed_drop_instances.append(instance_id)

    async def _try_claim_drop(
        self,
        instance_id: str,
        *,
        drop_name: str = "",
        drop_id: str = "",
        campaign: str = "",
        game: str = "",
        channel: ChannelRuntime | None = None,
    ) -> bool:
        instance_id = str(instance_id or "").strip()
        if not instance_id:
            return False
        if channel is not None:
            if not channel.enabled or not channel.drops_enabled:
                return False
        elif not self._any_drops_enabled():
            return False
        if instance_id in self._claimed_drop_instances:
            return True
        now = time.time()
        failed_at = self._drop_claim_failed_at.get(instance_id, 0.0)
        if failed_at and now - failed_at < 300.0:
            return False
        try:
            client = await self.client_for(self._proxy)
            outcome = await client.claim_drop(instance_id)
        except asyncio.CancelledError:
            raise
        except AuthError as exc:
            self._drop_claim_failed_at[instance_id] = now
            self.log.warning(
                "[DROPS] Не удалось получить дроп: токен не принят Twitch (%s)", exc
            )
            return False
        except GraphQLError as exc:
            code = (exc.code or "").upper()
            if code in _TERMINAL_DROP_CLAIM_ERRORS or "ALREADY_CLAIMED" in code:
                self._remember_claimed_drop(instance_id)
                return True
            self._drop_claim_failed_at[instance_id] = now
            self.log.warning(
                "[DROPS] Не удалось получить дроп %s: %s", instance_id, exc
            )
            return False
        except Exception as exc:  # noqa: BLE001
            self._drop_claim_failed_at[instance_id] = now
            self.log.debug("Ошибка получения дропа %s: %s", instance_id, exc)
            return False

        if not outcome.ok:
            code = str(outcome.error_code or outcome.status or "").upper()
            if code in _TERMINAL_DROP_CLAIM_ERRORS or "ALREADY_CLAIMED" in code:
                self._remember_claimed_drop(instance_id)
                return True
            self._drop_claim_failed_at[instance_id] = now
            self.log.warning(
                "[DROPS] Twitch не выдал дроп %s (статус %s)",
                instance_id,
                code or "?",
            )
            return False

        self._remember_claimed_drop(instance_id)
        self._drop_claim_failed_at.pop(instance_id, None)
        name = (
            drop_name
            or self._drop_names.get(instance_id)
            or (self._drop_names.get(drop_id) if drop_id else "")
            or instance_id
        )
        where = f"@{channel.login}" if channel is not None else "аккаунт"
        details: list[str] = []
        if campaign:
            details.append(f"кампания «{campaign}»")
        if game:
            details.append(game)
        suffix = f" ({', '.join(details)})" if details else ""
        self.log.info("[DROPS] %s: получен дроп «%s»%s", where, name, suffix)
        # После получения награды Twitch запускает следующий дроп только при
        # новом video-play — перезапускаем сессию просмотра этого канала.
        self._restart_drop_watch(channel)
        return True

    def _drop_event_channel(self) -> ChannelRuntime | None:
        """Канал, к которому относится событие дропса (сейчас смотрим)."""
        watching = [
            ch
            for ch in self.channels.values()
            if ch.watching and ch.enabled
        ]
        enabled = [ch for ch in watching if ch.drops_enabled]
        if not enabled:
            return None
        for ch in enabled:
            if ch.drops_active:
                return ch
        return enabled[0]

    def _restart_drop_watch(self, channel: ChannelRuntime | None) -> None:
        targets = (
            [channel]
            if channel is not None
            else [
                ch
                for ch in self.channels.values()
                if ch.watching and ch.enabled and ch.drops_enabled
            ]
        )
        changed = False
        for ch in targets:
            if ch is not None and ch.watching:
                self._watch_restarts.add(ch.login)
                changed = True
        if changed:
            self._watch_wake.set()

    def _handle_drop_event(self, mtype: str, data: dict[str, Any]) -> None:
        ch = self._drop_event_channel()
        if ch is None:
            return
        if mtype == "drop-progress":
            current = data.get("current_progress_min")
            required = data.get("required_progress_min")
            if isinstance(current, (int, float)) and isinstance(required, (int, float)):
                self.log.info(
                    "[DROPS] @%s: прогресс %d/%d мин",
                    ch.login,
                    int(current),
                    int(required),
                )
        elif mtype == "drop-claim":
            instance_id = str(data.get("drop_instance_id") or "")
            drop_id = str(data.get("drop_id") or "")
            if not instance_id:
                return
            name = self._drop_names.get(drop_id) or self._drop_names.get(instance_id) or ""
            self._spawn(
                self._try_claim_drop(
                    instance_id,
                    drop_name=name,
                    drop_id=drop_id,
                    channel=ch,
                ),
                f"drop-claim:{ch.login}",
            )

    async def _status_loop(self) -> None:
        while not self._stop.is_set():
            delay = self.settings.status_poll_seconds * random.uniform(0.9, 1.1)
            if await self._sleep_or_stop(delay):
                break
            await self.refresh_status()

    # --- бонусы ------------------------------------------------------------

    async def _initial_points(self) -> None:
        channels = [ch for ch in self.channels.values() if ch.enabled and ch.channel_id]
        if not channels:
            return
        semaphore = asyncio.Semaphore(3)

        async def one(ch: ChannelRuntime) -> None:
            async with semaphore:
                await self.refresh_points(ch, source="initial")
                await self._sleep_or_stop(0.15)

        await asyncio.gather(*(one(ch) for ch in channels), return_exceptions=True)

    async def _channel_loop(self, ch: ChannelRuntime) -> None:
        # Небольшой случайный сдвиг, чтобы запросы не шли пачкой.
        if await self._sleep_or_stop(random.uniform(0.5, 3.0)):
            return
        while not self._stop.is_set():
            if self.status == "auth_error":
                await self._sleep_or_stop(300.0)
                continue
            delay = self.settings.points_poll_seconds
            if not ch.live:
                delay = max(delay, self.settings.points_poll_offline_seconds)
            if ch.available_claim_id and ch.claim_enabled:
                wait = ch.claim_guard.retry_in()
                delay = min(delay, max(1.0, wait + 0.5)) if wait > 0 else 1.0
            delay *= random.uniform(0.9, 1.1)

            ch.refresh_event.clear()
            try:
                await asyncio.wait_for(ch.refresh_event.wait(), timeout=max(1.0, delay))
            except asyncio.TimeoutError:
                pass
            if self._stop.is_set():
                break
            if not ch.enabled:
                await self._sleep_or_stop(5.0)
                continue

            # Канал могли удалить/выключить во время работы.
            if self.channels.get(ch.login) is not ch:
                break
            try:
                await self.refresh_points(ch, source="poll")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                ch.last_error = str(exc)
                self.emit_channel(ch)
                self.log.debug("Ошибка опроса %s: %s", ch.login, exc)

    async def refresh_points(self, ch: ChannelRuntime, *, source: str = "poll") -> None:
        if not ch.channel_id:
            # Канал не найден/ещё не получили id — попробуем обновить статус.
            await self.refresh_status()
            if not ch.channel_id:
                return
        try:
            client = await self.client_for(self._proxy)
            pts = await client.fetch_community_points(ch.channel_id)
        except asyncio.CancelledError:
            raise
        except AuthError as exc:
            ch.last_error = str(exc)
            self._mark_auth_error(exc)
            self.emit_channel(ch)
            return
        except RateLimitError as exc:
            ch.last_error = str(exc)
            ch.claim_guard.next_attempt_at = time.time() + 60.0
            self.log.warning("%s: Twitch ограничил запросы (429); пауза канала 60 с", ch.login)
            self.emit_channel(ch)
            return
        except Exception as exc:  # noqa: BLE001
            ch.last_error = str(exc)
            self.stats["errors"] += 1
            if source == "initial":
                self.log.warning(
                    "Не удалось получить стартовый баланс %s: %s",
                    ch.login,
                    _error_text(exc),
                )
            else:
                self.log.warning(
                    "Не удалось получить баланс/бонус %s: %s",
                    ch.login,
                    _error_text(exc),
                )
            self.emit_channel(ch)
            return

        ch.last_points_at = time.time()
        ch.last_error = ""
        if pts is None or not pts.available:
            ch.points_available = False
            if not ch.points_unavailable_logged:
                self.log.info(
                    "[POINTS] %s: канальные баллы недоступны (не партнёр/нет программы или нет доступа)",
                    ch.login,
                )
                ch.points_unavailable_logged = True
            ch.available_claim_id = None
            self.emit_channel(ch)
            return
        if ch.points_unavailable_logged:
            ch.points_unavailable_logged = False
        ch.points_available = True
        if pts.subscribed is not None:
            ch.subscribed = bool(pts.subscribed)

        if pts.balance is not None:
            if not ch.balance_reported:
                if source == "initial":
                    self.log.info("[POINTS] %s: стартовый баланс %d", ch.login, pts.balance)
                ch.balance_reported = True
            elif pts.balance != ch.balance:
                delta = pts.balance - ch.balance
                if delta > 0:
                    self.log.info("[POINTS] Баланс %s: %d → %d (+%d)", ch.login, ch.balance, pts.balance, delta)
                elif source != "initial":
                    self.log.info("[POINTS] Баланс %s: %d → %d (%d)", ch.login, ch.balance, pts.balance, delta)
            ch.balance = pts.balance

        previous_claim = ch.available_claim_id
        ch.available_claim_id = pts.available_claim_id
        if ch.available_claim_id:
            if ch.available_claim_id != previous_claim:
                self.log.info("[BONUS] На канале %s доступен бонусный сундук", ch.login)
            await self._try_claim(ch, ch.available_claim_id)
        else:
            ch.claim_error = ""
            if source == "manual":
                self.log.info(
                    "[BONUS] %s: доступных бонусных сундуков сейчас нет", ch.login
                )
        self.emit_channel(ch)

    async def _try_claim(self, ch: ChannelRuntime, claim_id: str) -> None:
        if not ch.claim_enabled:
            return
        if claim_id in ch.successful_claim_ids:
            ch.available_claim_id = None
            return
        async with ch.claim_lock:
            if self._stop.is_set():
                return
            now = time.time()
            if now < ch.claim_guard.next_attempt_at:
                return
            if ch.available_claim_id != claim_id:
                return
            try:
                client = await self.client_for(self._proxy)
                outcome = await client.claim_channel_points(ch.channel_id, claim_id)
            except asyncio.CancelledError:
                raise
            except IntegrityChallengeError as exc:
                delay = ch.claim_guard.fail(self.settings, "integrity-check")
                ch.claim_error = "integrity"
                ch.last_error = str(exc)
                self.stats["errors"] += 1
                if ch.claim_guard.failures == 1:
                    self.log.warning(
                        "[BONUS] %s: Twitch не пропустил бонус (integrity-check). "
                        "Пауза только этого канала: повтор через ~%d с. Остальные каналы работают. "
                        "Если аккаунт в режиме «Токен из браузера» — бонусы, прогнозы, рейды и дропсы "
                        "не работают: откройте аккаунт и нажмите «Войти через Twitch (код)». "
                        "Причина: %s",
                        ch.login,
                        round(delay),
                        exc,
                    )
                else:
                    self.log.debug(
                        "[BONUS] %s: integrity-check снова не пройден (попытка %d), "
                        "следующая через ~%d с",
                        ch.login,
                        ch.claim_guard.failures,
                        round(delay),
                    )
                await self._maybe_rotate_device(ch)
                self.emit_channel(ch)
                return
            except AuthError as exc:
                ch.claim_error = "auth"
                self._mark_auth_error(exc)
                ch.claim_guard.fail(self.settings, "auth", base_override=300.0)
                self.emit_channel(ch)
                return
            except RateLimitError as exc:
                delay = ch.claim_guard.fail(self.settings, "429", base_override=120.0)
                ch.claim_error = "rate-limit"
                self.log.warning("[BONUS] %s: Twitch ограничил запросы; повтор через ~%d с", ch.login, round(delay))
                self.emit_channel(ch)
                return
            except TwitchError as exc:
                delay = ch.claim_guard.fail(self.settings, "network")
                ch.claim_error = "network"
                self.log.warning(
                    "[BONUS] %s: не удалось получить бонус %s: %s. Повтор через ~%d с",
                    ch.login,
                    claim_id,
                    _error_text(exc),
                    round(delay),
                )
                self.emit_channel(ch)
                return

            if outcome.ok:
                self._on_claim_success(ch, outcome, claim_id)
            else:
                code = outcome.error_code or "UNKNOWN"
                if code in _TERMINAL_CLAIM_ERRORS:
                    ch.successful_claim_ids.append(claim_id)
                    ch.available_claim_id = None
                    ch.claim_guard.reset()
                    ch.claim_error = ""
                    self.log.info(
                        "[BONUS] %s: бонус %s уже недоступен (код %s) — помечаю обработанным",
                        ch.login,
                        claim_id,
                        code,
                    )
                else:
                    delay = ch.claim_guard.fail(self.settings, f"error:{code}", base_override=60.0)
                    ch.claim_error = f"error:{code}"
                    self.log.warning(
                        "[BONUS] %s: не удалось получить бонус %s — код %s; повтор через ~%d с",
                        ch.login,
                        claim_id,
                        code,
                        round(delay),
                    )
                self.emit_channel(ch)

    def _on_claim_success(self, ch: ChannelRuntime, outcome: ClaimOutcome, claim_id: str) -> None:
        if claim_id not in ch.successful_claim_ids:
            ch.successful_claim_ids.append(claim_id)
        ch.available_claim_id = None
        ch.claim_guard.reset()
        ch.claim_error = ""
        ch.last_error = ""
        if outcome.current_points is not None:
            ch.balance = outcome.current_points
        total = int(outcome.points_earned_total or 0)
        self.stats["claims"] += 1
        self.stats["points_claimed"] += total
        self.history.claim(ch.login, total)

        multipliers: list[str] = []
        for item in outcome.multipliers:
            try:
                factor = 1.0 + float(item.get("factor") or 0)
            except (TypeError, ValueError):
                continue
            reason = item.get("reasonCode")
            multipliers.append(f"x{factor:g}" + (f" ({reason})" if reason else ""))
        mult_text = f", множители: {', '.join(multipliers)}" if multipliers else ""
        balance_text = f", баланс {ch.balance}" if ch.balance is not None else ""
        baseline = outcome.points_earned_baseline if outcome.points_earned_baseline is not None else "?"
        self.log.info(
            "[BONUS] %s: получен бонус +%d очков (база: %s%s)%s",
            ch.login,
            total,
            baseline,
            mult_text,
            balance_text,
        )
        self.emit_channel(ch)
        self.emit(
            {
                "type": "bonus",
                "account_id": self.config.id,
                "login": ch.login,
                "display_name": ch.display_name,
                "points": total,
                "balance": ch.balance,
            }
        )

    async def _maybe_rotate_device(self, ch: ChannelRuntime) -> None:
        threshold = self.settings.device_rotate_after_failures
        if threshold <= 0 or ch.claim_guard.failures < threshold:
            return
        cooldown = self.settings.device_rotate_cooldown_minutes * 60.0
        now = time.time()
        if now - self._last_device_rotation < cooldown:
            return
        self._last_device_rotation = now
        rotate_device(self.state)
        save_session_state(self.state, self.state_dir)
        for client in self.clients.values():
            client.invalidate_integrity()
            client.invalidate_client_version()
        self.log.warning(
            "[BONUS] %s: %d неудач подряд — создаю новую веб-сессию (device id) и обновляю "
            "Client-Version, чтобы пройти integrity-check. Повторные попытки продолжаются.",
            ch.login,
            ch.claim_guard.failures,
        )
        self.emit(
            {
                "type": "account",
                "account_id": self.config.id,
                "status": "device_rotated",
                "message": "Новая веб-сессия создана",
                "user": dict(self.user),
            }
        )

    def _mark_auth_error(self, exc: Exception) -> None:
        message = str(exc)
        if self.status != "auth_error":
            self.log.error("Токен аккаунта не принимается Twitch: %s", message)
        self.status = "auth_error"
        self.status_message = message
        self.stats["errors"] += 1
        self.emit(
            {
                "type": "account",
                "account_id": self.config.id,
                "status": "auth_error",
                "message": message,
                "user": dict(self.user),
            }
        )

    # --- PubSub ------------------------------------------------------------

    def _start_pubsub(self) -> None:
        if not self.user:
            return
        channels = [
            ch for ch in self.channels.values() if ch.enabled and ch.channel_id
        ]
        any_predictions = any(
            ch.enabled and ch.predictions_enabled for ch in self.channels.values()
        )
        any_drops = any(
            ch.enabled and ch.drops_enabled for ch in self.channels.values()
        )

        try:
            client = self.clients.get(self._proxy)
            if client is None or not client.is_open:
                self.log.debug("PubSub пропущен: клиент не создан")
                return
            subscriptions: list[Subscription] = [
                Subscription(community_points_user_topic(self.user["id"]), auth=True)
            ]
            if any_predictions:
                subscriptions.append(
                    Subscription(predictions_user_topic(self.user["id"]), auth=True)
                )
            if any_drops:
                subscriptions.append(
                    Subscription(f"user-drop-events.{self.user['id']}", auth=True)
                )
            for ch in channels:
                subscriptions.append(Subscription(video_playback_topic(ch.channel_id), auth=False))
                if ch.predictions_enabled:
                    subscriptions.append(
                        Subscription(predictions_channel_topic(ch.channel_id), auth=False)
                    )
                if ch.raids_enabled:
                    subscriptions.append(Subscription(raid_topic(ch.channel_id), auth=False))
            manager = PubSubManager(
                client.http_session,
                self.config.token,
                subscriptions,
                self._on_pubsub_message,
                proxy=self._proxy,
                max_topics_per_connection=self.settings.max_topics_per_connection,
            )
            manager.start()
            self.pubsubs.append(manager)
        except Exception as exc:  # noqa: BLE001
            self.log.warning(
                "PubSub не запущен (%s): %s",
                display_proxy(self._proxy) if self._proxy else "без прокси",
                exc,
            )

    def _start_chat(self) -> None:
        if not self.settings.chat_mentions:
            return
        login = str(self.user.get("login") or "")
        if not login:
            return
        logins = [ch.login for ch in self.channels.values() if ch.enabled]
        if not logins:
            return
        client = self.clients.get(self._proxy)
        if client is None or not client.is_open:
            return
        self._chat = ChatWatcher(
            client.http_session,
            login,
            logins,
            self._on_mention,
            account_id=self.config.id,
            proxy=self._proxy,
        )
        self._chat.start()

    def _on_mention(self, payload: dict[str, Any]) -> None:
        self.emit(payload)
        self.log.info(
            "[CHAT] @%s упомянул(а) вас в #%s: %s",
            payload.get("login") or "?",
            payload.get("channel") or "?",
            payload.get("message") or "",
        )

    def _on_pubsub_message(self, topic: str, payload: dict[str, Any]) -> None:
        mtype = str(payload.get("type") or "")
        if topic.startswith("raid."):
            if mtype == "raid_update_v2":
                channel_id = topic.rsplit(".", 1)[-1]
                ch = self.by_channel_id.get(channel_id)
                if ch is not None and ch.enabled and ch.raids_enabled:
                    self._spawn(self._handle_raid(ch, payload), f"raid:{ch.login}")
            return
        data = payload.get("data")
        if not isinstance(data, dict):
            data = {}

        if topic.startswith("community-points-user-v1."):
            self._handle_user_points_event(mtype, data)
        elif topic.startswith("user-drop-events."):
            self._handle_drop_event(mtype, data)
        elif topic.startswith("predictions-channel-v1."):
            self._handle_prediction_event(mtype, data, topic.rsplit(".", 1)[-1])
        elif topic.startswith("predictions-user-v1."):
            self._handle_prediction_result(mtype, data)
        elif topic.startswith("video-playback-by-id."):
            channel_id = topic.rsplit(".", 1)[-1]
            ch = self.by_channel_id.get(channel_id)
            if ch is None:
                return
            if mtype == "stream-up":
                self._spawn(self._handle_stream_up(ch), f"stream-up:{ch.login}")
            elif mtype == "stream-down":
                if ch.live:
                    self._apply_info(
                        ch,
                        ChannelInfo(
                            login=ch.login,
                            user_id=ch.channel_id,
                            display_name=ch.display_name,
                            live=False,
                        ),
                        announce=True,
                    )
                    self.emit_channel(ch)

    def _handle_user_points_event(self, mtype: str, data: dict[str, Any]) -> None:
        if mtype == "claim-available":
            claim = data.get("claim") if isinstance(data.get("claim"), dict) else {}
            gain = claim.get("point_gain") if isinstance(claim.get("point_gain"), dict) else {}
            claim_id = claim.get("id")
            channel_id = str(gain.get("channel_id") or claim.get("channel_id") or "")
            ch = self.by_channel_id.get(channel_id)
            if not claim_id or ch is None:
                return
            points = gain.get("baseline_points") or gain.get("total_points")
            self.log.info(
                "[BONUS] На канале %s доступен бонусный сундук%s",
                ch.login,
                f" (базово +{points} очков)" if points else "",
            )
            ch.refresh_event.set()
            self._watch_wake.set()

        elif mtype == "claim-claimed":
            claim = data.get("claim") if isinstance(data.get("claim"), dict) else {}
            gain = claim.get("point_gain") if isinstance(claim.get("point_gain"), dict) else {}
            claim_id = claim.get("id")
            channel_id = str(gain.get("channel_id") or claim.get("channel_id") or "")
            ch = self.by_channel_id.get(channel_id)
            if ch is not None and claim_id and ch.available_claim_id == str(claim_id):
                ch.available_claim_id = None
                self.emit_channel(ch)
            self.log.debug("PubSub claim-claimed: канал %s, claim %s", channel_id, claim_id)

        elif mtype == "points-earned":
            balance_node = data.get("balance") if isinstance(data.get("balance"), dict) else {}
            gain = data.get("point_gain") if isinstance(data.get("point_gain"), dict) else {}
            channel_id = str(balance_node.get("channel_id") or gain.get("channel_id") or "")
            total_raw = gain.get("total_points")
            total = int(total_raw) if isinstance(total_raw, (int, float)) else 0
            reason = str(gain.get("reason_code") or "?")
            balance_raw = balance_node.get("balance")
            ch = self.by_channel_id.get(channel_id)
            self.stats["points_observed"] += total
            if ch is not None:
                if total:
                    self.history.points(ch.login, total, reason)
                if isinstance(balance_raw, (int, float)):
                    ch.balance = int(balance_raw)
                    ch.balance_reported = True
                suffix = f", баланс {ch.balance}" if ch.balance is not None else ""
                if reason == "WATCH_STREAK":
                    self.log.info("[POINTS] +%d очков на %s: награда за watch streak%s", total, ch.login, suffix)
                elif reason == "RAID":
                    self.stats["raid_points"] += total
                    self.log.info("[RAID] +%d очков на %s за участие в рейде%s", total, ch.login, suffix)
                else:
                    self.log.info("[POINTS] +%d очков на %s (%s)%s", total, ch.login, reason, suffix)
                self.emit_channel(ch)
            else:
                if reason == "RAID":
                    self.stats["raid_points"] += total
                self.log.debug("[POINTS] +%d очков для неизвестного канала %s (%s)", total, channel_id, reason)

    # --- рейды -------------------------------------------------------------

    async def _handle_raid(self, ch: ChannelRuntime, payload: dict[str, Any]) -> None:
        raid = payload.get("raid") if isinstance(payload.get("raid"), dict) else {}
        raid_id = str(raid.get("id") or "")
        if not raid_id or raid_id in ch.joined_raids:
            return
        target = str(raid.get("target_login") or raid.get("target_display_name") or "?")
        source = str(
            raid.get("source_display_name") or raid.get("source_login") or ch.display_name
        )
        ch.joined_raids.append(raid_id)
        self.log.info("[RAID] %s: рейд %s → %s, присоединяюсь…", ch.login, source, target)
        try:
            client = await self.client_for(self._proxy)
            outcome = await client.join_raid(raid_id)
        except asyncio.CancelledError:
            raise
        except IntegrityChallengeError as exc:
            self.stats["errors"] += 1
            if not ch.raid_integrity_warned:
                ch.raid_integrity_warned = True
                if self.config.auth_type != "tv":
                    self.log.warning(
                        "[RAID] %s: рейд отклонён (integrity-check). В режиме «Токен из браузера» "
                        "рейды не работают — откройте аккаунт и нажмите «Войти через Twitch (код)». "
                        "Причина: %s",
                        ch.login,
                        exc,
                    )
                else:
                    self.log.warning(
                        "[RAID] %s: рейд отклонён (integrity-check): %s", ch.login, exc
                    )
            else:
                self.log.debug("[RAID] %s: рейд снова отклонён: %s", ch.login, exc)
            return
        except AuthError as exc:
            self._mark_auth_error(exc)
            return
        except TwitchError as exc:
            if raid_id in ch.joined_raids:
                ch.joined_raids.remove(raid_id)
            self.stats["errors"] += 1
            self.log.warning(
                "[RAID] %s: не удалось присоединиться к рейду: %s",
                ch.login,
                _error_text(exc),
            )
            return
        if outcome.ok:
            self.stats["raids"] += 1
            self.history.raid(ch.login, target)
            self.log.info(
                "[RAID] %s: участвую в рейде на %s (+250 баллов начислятся на канале назначения)",
                ch.login,
                target,
            )
        else:
            self.log.warning(
                "[RAID] %s: Twitch отклонил рейд (%s)",
                ch.login,
                outcome.error_code or "UNKNOWN",
            )

    # --- прогнозы ----------------------------------------------------------

    def _handle_prediction_event(
        self, mtype: str, data: dict[str, Any], channel_id: str
    ) -> None:
        event = data.get("event")
        if not isinstance(event, dict) or not event.get("id"):
            return
        event_id = str(event["id"])
        self._predictions[event_id] = event
        ch = self.by_channel_id.get(str(channel_id))
        if mtype != "event-created" or str(event.get("status")) != "ACTIVE":
            return
        if ch is None or not ch.enabled or not ch.predictions_enabled:
            return
        if event_id in self._prediction_bets:
            return
        self._prediction_bets.add(event_id)
        window = float(event.get("prediction_window_seconds") or 60.0)
        self.log.info(
            "[PREDICT] %s: прогноз «%s», до закрытия %.0f с",
            ch.login,
            event.get("title") or "без названия",
            window,
        )
        self._spawn(self._place_bet_later(ch, event_id, window), f"predict:{event_id}")

    def _choose_outcome(self, outcomes: list[dict[str, Any]]) -> dict[str, Any] | None:
        usable = [item for item in outcomes if isinstance(item, dict) and item.get("id")]
        if not usable:
            return None
        strategy = self.settings.prediction_strategy

        def total_points(item: dict[str, Any]) -> int:
            raw = item.get("total_points", item.get("totalPoints"))
            return int(raw) if isinstance(raw, (int, float)) else 0

        if strategy == "blue":
            return usable[0]
        if strategy == "pink":
            return usable[1] if len(usable) > 1 else usable[0]
        if strategy == "odds":
            return min(usable, key=total_points)
        return max(usable, key=total_points)

    async def _place_bet_later(
        self, ch: ChannelRuntime, event_id: str, window: float
    ) -> None:
        # Ждём ближе к закрытию окна: коэффициенты становятся точнее.
        delay = max(5.0, min(window - 12.0, 180.0))
        if await self._sleep_or_stop(delay):
            return
        if not ch.enabled or not ch.predictions_enabled:
            return
        event = self._predictions.get(event_id)
        if not event or str(event.get("status")) != "ACTIVE":
            self.log.info("[PREDICT] %s: прогноз уже закрыт, ставка пропущена", ch.login)
            return
        outcome = self._choose_outcome(list(event.get("outcomes") or []))
        if outcome is None:
            return
        if ch.balance is None:
            await self.refresh_points(ch, source="prediction")
        balance = int(ch.balance or 0)
        if balance < 10:
            self.log.info(
                "[PREDICT] %s: для ставки нужно минимум 10 баллов (сейчас %d)",
                ch.login,
                balance,
            )
            return
        points = int(balance * self.settings.prediction_percent / 100)
        points = max(10, min(points, int(self.settings.prediction_max_points), balance))
        try:
            client = await self.client_for(self._proxy)
            result = await client.make_prediction(event_id, str(outcome["id"]), points)
        except asyncio.CancelledError:
            raise
        except IntegrityChallengeError as exc:
            self.stats["errors"] += 1
            if self.config.auth_type != "tv":
                self.log.warning(
                    "[PREDICT] %s: ставка отклонена integrity-check. В режиме «Токен из браузера» "
                    "прогнозы не работают — нажмите «Войти через Twitch (код)». Причина: %s",
                    ch.login,
                    exc,
                )
            else:
                self.log.warning("[PREDICT] %s: ставка отклонена integrity-check: %s", ch.login, exc)
            return
        except TwitchError as exc:
            self.stats["errors"] += 1
            self.log.warning(
                "[PREDICT] %s: не удалось сделать ставку: %s",
                ch.login,
                _error_text(exc),
            )
            return
        title = str(outcome.get("title") or outcome.get("name") or "?")
        if result.ok:
            self._prediction_logins[event_id] = ch.login
            self.history.prediction_bet(
                ch.login, event_id, points, str(event.get("title") or ""), title
            )
            self.log.info(
                "[PREDICT] %s: ставка %d баллов на «%s» в прогнозе «%s»",
                ch.login,
                points,
                title,
                event.get("title") or "",
            )
        else:
            self.log.warning(
                "[PREDICT] %s: Twitch отклонил ставку (%s)",
                ch.login,
                result.error_code or "UNKNOWN",
            )

    def _handle_prediction_result(self, mtype: str, data: dict[str, Any]) -> None:
        if mtype != "prediction-result":
            return
        prediction = data.get("prediction")
        if not isinstance(prediction, dict):
            return
        result = prediction.get("result")
        if not isinstance(result, dict):
            return
        event_id = str(prediction.get("event_id") or "")
        title = str(self._predictions.get(event_id, {}).get("title") or event_id)
        outcome = str(result.get("type") or result.get("result_type") or "?")
        raw_points = result.get("points_won", result.get("pointsWon"))
        points = int(raw_points) if isinstance(raw_points, (int, float)) else 0
        login = self._prediction_logins.get(event_id, "")
        if login:
            self.history.prediction_result(login, event_id, points, outcome, title)
        if outcome.upper() == "WIN":
            self.log.info("[PREDICT] Прогноз «%s»: победа, +%d баллов", title, points)
        else:
            self.log.info("[PREDICT] Прогноз «%s»: %s, %+d баллов", title, outcome, points)

    async def _handle_stream_up(self, ch: ChannelRuntime) -> None:
        try:
            client = await self.client_for(self._proxy)
            infos = await client.fetch_channels([ch.login])
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            self.log.warning(
                "Не удалось проверить stream-up для %s: %s",
                ch.login,
                _error_text(exc),
            )
            return
        info = infos.get(ch.login)
        if info is not None and info.live:
            self._apply_info(ch, info, announce=True)
            self.emit_channel(ch)

    # --- просмотр ----------------------------------------------------------

    @property
    def watch_limit(self) -> int:
        """Сколько каналов можно смотреть одновременно (Twitch обычно не больше 4)."""
        try:
            value = int(self.settings.watch_slots)
        except (TypeError, ValueError):
            value = 4
        return max(1, min(4, value))

    def _watch_candidates(self) -> list[ChannelRuntime]:
        return [
            ch
            for ch in self.channels.values()
            if ch.enabled
            and (ch.watch_enabled or ch.drops_active)
            and ch.live
            and ch.stream_id
        ]

    @staticmethod
    def _watch_rank(ch: ChannelRuntime) -> tuple[int, int]:
        """Ранг для слотов: приоритет, затем каналы с активными дропсами."""
        return (int(ch.config.priority), 1 if ch.drops_active else 0)

    def _best_watch_candidate(
        self,
        watching: set[str],
        blocked_until: dict[str, float],
        now: float,
    ) -> ChannelRuntime | None:
        options = [
            ch
            for ch in self._watch_candidates()
            if ch.login not in watching and blocked_until.get(ch.login, 0.0) <= now
        ]
        if not options:
            return None
        # Сначала высокий приоритет, затем каналы с доступными дропсами,
        # затем меньше суммарно просмотрено — так каналы с равным приоритетом
        # получают минуты по очереди.
        options.sort(
            key=lambda ch: (
                -ch.config.priority,
                -int(ch.drops_active),
                ch.watch_minutes,
            )
        )
        return options[0]

    def _stop_slot(self, slot: WatchSlot, reason: str = "") -> None:
        if reason:
            self.log.info("[WATCH] %s: %s", slot.channel.display_name, reason)
        if slot.channel.watching:
            slot.channel.watching = False
            self.emit_channel(slot.channel)

    def _start_rotate_at(self) -> float:
        minutes = self.settings.watch_rotate_minutes
        return time.monotonic() + minutes * 60.0 if minutes > 0 else float("inf")

    def _try_rotate(self, slot: WatchSlot, slots: dict[str, WatchSlot]) -> bool:
        """Пробует заменить сессию на канал, который ещё не смотрят."""
        rotate_seconds = self.settings.watch_rotate_minutes * 60.0
        if rotate_seconds <= 0:
            slot.rotate_at = float("inf")
            return False
        slot_rank = self._watch_rank(slot.channel)
        options = [
            ch
            for ch in self._watch_candidates()
            if ch.login not in slots and self._watch_rank(ch) >= slot_rank
        ]
        if slot.channel.drops_active:
            # Канал с активными дропсами не меняем на обычный: копим минуты
            # кампании, пока награды не собраны (или канал не стал офлайн).
            options = [ch for ch in options if ch.drops_active]
        if not options:
            slot.rotate_at = time.monotonic() + (
                60.0 if slot.channel.drops_active else rotate_seconds
            )
            return False
        options.sort(key=lambda ch: (ch.watch_minutes, -ch.config.priority, -int(ch.drops_active)))
        target = options[0]
        self.log.info(
            "[WATCH] Ротация: %s → %s (P%d)",
            slot.channel.display_name,
            target.display_name,
            target.config.priority,
        )
        self._stop_slot(slot)
        return True

    async def _start_watch(self, ch: ChannelRuntime) -> tuple[WatchSession, float] | None:
        if not ch.stream_id or not self.user:
            return None
        try:
            client = await self.client_for(self._proxy)
            token = await client.fetch_playback_token(ch.login)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            ch.last_error = str(exc)
            self.emit_channel(ch)
            self.log.warning(
                "[WATCH] PlaybackAccessToken для %s не получен: %s",
                ch.login,
                _error_text(exc),
            )
            return None
        if token is None:
            self.log.warning("[WATCH] Токен просмотра %s пуст — возможно, эфир уже закончился", ch.login)
            return None

        ctx = SpadeContext(
            user_id=self.user["id"],
            user_login=self.user.get("login") or "",
            channel_login=ch.login,
            channel_id=ch.channel_id,
            broadcast_id=ch.stream_id,
            device_id=self.state.device_id,
            app_session_id=self.state.app_session_id,
            page_session_id=self.state.page_session_id,
            tab_session_id=self.state.tab_session_id,
            benchmark_session_id=self.state.benchmark_session_id,
            benchmark_server_id=self.state.benchmark_server_id,
            localstorage_device_id=self.state.localstorage_device_id,
            client_version=client.client_version,
            game_id=ch.game_id,
            game_name=ch.game_name,
            broadcaster_software=ch.broadcaster_software,
            language=self.settings.language,
            received_language="en-US" if self.settings.language == "en" else self.settings.language,
        )
        first_offset = round(random.uniform(20.0, 45.0), 3)
        session = WatchSession(ctx, first_offset_seconds=first_offset)
        try:
            await client.send_spade_events([session.video_play_event()])
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            ch.last_error = str(exc)
            self.emit_channel(ch)
            self.log.warning(
                "[WATCH] Не удалось отправить video-play для %s: %s",
                ch.login,
                _error_text(exc),
            )
            return None
        self.stats["watch_sessions"] += 1
        ch.watching = True
        ch.minutes_sent = 0
        ch.last_error = ""
        self._watch_restarts.discard(ch.login)
        self.emit_channel(ch)
        self.log.info(
            "[WATCH] Смотрю %s (%s), stream %s; первое начисление через ~%.0f с",
            ch.display_name,
            ch.login,
            ch.stream_id,
            first_offset,
        )
        return session, first_offset

    async def _watch_loop(self) -> None:
        limit = self.watch_limit
        slots: dict[str, WatchSlot] = {}
        blocked_until: dict[str, float] = {}
        idle_logged = False
        self.log.info(
            "[WATCH] Одновременных просмотров: %d "
            "(приоритеты 0–5 действуют только при конкуренции за слоты)",
            limit,
        )

        while not self._stop.is_set():
            if self.status == "auth_error":
                for slot in slots.values():
                    self._stop_slot(slot, "токен отклонён — просмотр остановлен")
                slots.clear()
                await self._sleep_or_stop(300.0)
                continue

            # 1. Проверяем действующие сессии и ротацию.
            now = time.monotonic()
            for login in list(slots):
                slot = slots[login]
                ch = slot.channel
                if not ch.enabled or (not ch.watch_enabled and not ch.drops_active):
                    self._stop_slot(slot, "канал отключён")
                    del slots[login]
                elif not ch.live or not ch.stream_id:
                    self._stop_slot(slot, "офлайн — сессия завершена")
                    del slots[login]
                elif ch.stream_id != slot.stream_id:
                    self._stop_slot(slot, "стрим перезапущен — нужна новая сессия")
                    del slots[login]
                elif ch.login in self._watch_restarts:
                    # Сразу после получения дропа Twitch ждёт новый video-play,
                    # чтобы начать прогресс следующей награды.
                    self._watch_restarts.discard(ch.login)
                    self._stop_slot(
                        slot, "дроп получен — перезапуск просмотра для следующей награды"
                    )
                    del slots[login]
                elif slot.rotate_at <= now and self._try_rotate(slot, slots):
                    del slots[login]

            # 2. Заполняем свободные слоты; при необходимости вытесняем
            #    канал с меньшим приоритетом.
            while not self._stop.is_set():
                now = time.monotonic()
                watching = set(slots)
                if len(slots) >= limit:
                    victim = min(
                        slots.values(),
                        key=lambda s: (
                            self._watch_rank(s.channel),
                            -s.channel.watch_minutes,
                        ),
                    )
                    candidate = self._best_watch_candidate(watching, blocked_until, now)
                    if (
                        candidate is None
                        or self._watch_rank(candidate) <= self._watch_rank(victim.channel)
                    ):
                        break
                    self.log.info(
                        "[WATCH] Приоритет: %s (P%d%s) вытесняет %s (P%d%s)",
                        candidate.display_name,
                        candidate.config.priority,
                        ", дропсы" if candidate.drops_active else "",
                        victim.channel.display_name,
                        victim.channel.config.priority,
                        ", дропсы" if victim.channel.drops_active else "",
                    )
                    self._stop_slot(victim)
                    del slots[victim.channel.login]
                    continue

                candidate = self._best_watch_candidate(watching, blocked_until, now)
                if candidate is None:
                    break
                started = await self._start_watch(candidate)
                if started is None:
                    blocked_until[candidate.login] = time.monotonic() + 30.0
                    continue
                session, first_offset = started
                slots[candidate.login] = WatchSlot(
                    channel=candidate,
                    session=session,
                    stream_id=candidate.stream_id or "",
                    next_minute_at=time.monotonic() + first_offset,
                    rotate_at=self._start_rotate_at(),
                )
                self.log.info(
                    "[WATCH] Слот %d/%d: %s (P%d)",
                    len(slots),
                    limit,
                    candidate.display_name,
                    candidate.config.priority,
                )

            # 3. Отправляем minute-watched по каждой сессии.
            for slot in list(slots.values()):
                now = time.monotonic()
                if slot.next_minute_at > now:
                    continue
                slot.minutes_logged += 1
                event = slot.session.minute_watched_event(slot.minutes_logged)
                try:
                    client = await self.client_for(self._proxy)
                    await client.send_spade_events([event])
                    self.stats["watch_minutes"] += 1
                    slot.channel.watch_minutes += 1
                    slot.channel.minutes_sent = slot.minutes_logged
                    self.emit_channel(slot.channel)
                    self.log.debug(
                        "[WATCH] minute-watched #%d для %s",
                        slot.minutes_logged,
                        slot.channel.login,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    self.log.warning(
                        "[WATCH] Не удалось отправить minute-watched для %s: %s",
                        slot.channel.login,
                        _error_text(exc),
                    )
                now = time.monotonic()
                slot.next_minute_at += 60.0
                if slot.next_minute_at < now + 5.0:
                    slot.next_minute_at = now + 60.0

            # 4. Ждём ближайшего события: минуты, ротации, stream-up.
            if not slots:
                if not idle_logged:
                    self.log.info(
                        "[WATCH] Нет live-каналов для симуляции просмотра; жду stream-up…"
                    )
                    idle_logged = True
                self._watch_wake.clear()
                await self._wait_watch(30.0)
                continue

            idle_logged = False
            now = time.monotonic()
            deadline = min(
                [slot.next_minute_at for slot in slots.values()]
                + [slot.rotate_at for slot in slots.values()]
            )
            timeout = max(0.05, min(deadline - now, 30.0))
            self._watch_wake.clear()
            await self._wait_watch(timeout)

    # --- команды из GUI ----------------------------------------------------

    async def force_refresh(self, login: str | None = None) -> None:
        if login is None:
            await self.refresh_status()
            for ch in self.channels.values():
                if ch.enabled:
                    ch.refresh_event.set()
            return
        ch = self.channels.get(login)
        if ch is not None:
            ch.refresh_event.set()
            await self.refresh_points(ch, source="manual")

    async def force_claim(self, login: str) -> None:
        ch = self.channels.get(login)
        if ch is None or not ch.claim_enabled:
            return
        ch.claim_guard.reset()
        await self.refresh_points(ch, source="manual")


# ---------------------------------------------------------------------------
# Движок
# ---------------------------------------------------------------------------


class MinerEngine:
    def __init__(self, config: AppConfig, emit: Callable[[dict[str, Any]], None]) -> None:
        self.config = copy.deepcopy(config)
        self._emit_raw = emit
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._commands: asyncio.Queue[tuple[str, dict[str, Any]]] | None = None
        self._running = threading.Event()
        self._stop_requested = threading.Event()
        self._started_at = 0.0
        self.accounts: list[AccountRuntime] = []
        self._accounts_by_id: dict[str, AccountRuntime] = {}
        self._final_error: str = ""

    # --- управление из GUI -------------------------------------------------

    @property
    def is_running(self) -> bool:
        return self._running.is_set()

    def start(self) -> None:
        if self._running.is_set():
            return
        self._stop_requested.clear()
        self._running.set()
        self._thread = threading.Thread(target=self._thread_main, name="t-miner-engine", daemon=True)
        self._thread.start()

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._main())
        except Exception as exc:  # noqa: BLE001
            self._final_error = str(exc)
            logging.getLogger("miner.engine").exception("Движок аварийно остановлен: %s", exc)
            self.emit({"type": "engine", "state": "error", "message": str(exc)})
        finally:
            self._running.clear()
            self._loop = None
            self._stop_event = None
            self._commands = None
            self.emit({"type": "engine", "state": "stopped", "message": self._final_error})

    def stop(self) -> None:
        self._stop_requested.set()
        loop = self._loop
        event = self._stop_event
        if loop is not None and event is not None:
            try:
                loop.call_soon_threadsafe(event.set)
                return
            except RuntimeError:
                pass
        if self._thread is None:
            self._running.clear()

    def send_command(self, name: str, payload: dict[str, Any] | None = None) -> None:
        loop = self._loop
        commands = self._commands
        if loop is None or commands is None:
            return
        try:
            loop.call_soon_threadsafe(commands.put_nowait, (name, payload or {}))
        except RuntimeError:
            pass

    def wait(self, timeout: float = 3.0) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)

    def emit(self, event: dict[str, Any]) -> None:
        try:
            self._emit_raw(event)
        except Exception:  # noqa: BLE001
            pass

    # --- asyncio -----------------------------------------------------------

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        self._commands = asyncio.Queue()
        self._started_at = time.time()

        if self._stop_requested.is_set():
            return

        enabled = [acc for acc in self.config.accounts if acc.enabled and acc.token and acc.channels]
        if not enabled:
            raise ConfigError("Нет ни одного включённого аккаунта с токеном и каналами.")

        self.emit({"type": "engine", "state": "starting"})
        logging.getLogger("miner.engine").info(
            "Запуск: аккаунтов %d, каналов %d",
            len(enabled),
            sum(len(acc.channels) for acc in enabled),
        )

        self.accounts = [AccountRuntime(acc, self.config.settings, self.emit) for acc in enabled]
        self._accounts_by_id = {acc.config.id: acc for acc in self.accounts}
        account_tasks = [asyncio.create_task(acc.run(), name=f"account:{acc.config.id}") for acc in self.accounts]
        stats_task = asyncio.create_task(self._stats_loop(), name="stats-loop")
        command_task = asyncio.create_task(self._command_loop(), name="command-loop")

        self.emit({"type": "engine", "state": "running"})

        await self._stop_event.wait()
        self.emit({"type": "engine", "state": "stopping"})

        await asyncio.gather(*(acc.stop() for acc in self.accounts), return_exceptions=True)
        for task in account_tasks:
            task.cancel()
        await asyncio.gather(*account_tasks, return_exceptions=True)
        for task in (stats_task, command_task):
            task.cancel()
        await asyncio.gather(stats_task, command_task, return_exceptions=True)
        self._emit_stats()
        logging.getLogger("miner.engine").info(
            "Движок остановлен за %.0f с.", time.time() - self._started_at
        )

    async def _command_loop(self) -> None:
        assert self._commands is not None
        while True:
            name, payload = await self._commands.get()
            try:
                if name == "stop":
                    assert self._stop_event is not None
                    self._stop_event.set()
                    return
                if name == "refresh":
                    account_id = payload.get("account_id")
                    login = payload.get("login")
                    targets = (
                        [self._accounts_by_id[account_id]]
                        if account_id in self._accounts_by_id
                        else self.accounts
                    )
                    for account in targets:
                        await account.force_refresh(login)
                elif name == "claim":
                    account_id = payload.get("account_id")
                    login = payload.get("login")
                    account = self._accounts_by_id.get(account_id)
                    if account is not None and login:
                        await account.force_claim(login)
                elif name == "claim_all":
                    account_id = payload.get("account_id")
                    targets = (
                        [self._accounts_by_id[account_id]]
                        if account_id in self._accounts_by_id
                        else self.accounts
                    )
                    for account in targets:
                        checked = 0
                        for channel in account.channels.values():
                            if channel.enabled and channel.claim_enabled:
                                channel.claim_guard.reset()
                                channel.refresh_event.set()
                                checked += 1
                        if checked:
                            account.log.info(
                                "[BONUS] Ручная проверка сундуков: каналов — %d", checked
                            )
                        else:
                            account.log.info(
                                "[BONUS] Нет каналов с включённым действием «Бонусы»"
                            )
                elif name == "set_priority":
                    account = self._accounts_by_id.get(str(payload.get("account_id") or ""))
                    login = str(payload.get("login") or "")
                    channel = account.channels.get(login) if account is not None else None
                    if channel is not None:
                        try:
                            channel.config.priority = max(0, min(5, int(payload.get("priority") or 0)))
                        except (TypeError, ValueError):
                            pass
                        else:
                            account.emit_channel(channel)
                            account._watch_wake.set()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logging.getLogger("miner.engine").warning("Команда %s не выполнена: %s", name, exc)
            finally:
                self._commands.task_done()

    async def _stats_loop(self) -> None:
        while True:
            await asyncio.sleep(3.0)
            self._emit_stats()

    def _emit_stats(self) -> None:
        totals = {
            "claims": 0,
            "points_claimed": 0,
            "points_observed": 0,
            "watch_minutes": 0,
            "watch_sessions": 0,
            "raids": 0,
            "raid_points": 0,
            "errors": 0,
        }
        accounts: dict[str, Any] = {}
        for account in self.accounts:
            for key in totals:
                totals[key] += int(account.stats.get(key, 0))
            accounts[account.config.id] = {
                "status": account.status,
                "message": account.status_message,
                **{key: account.stats.get(key, 0) for key in totals},
            }
        totals["uptime"] = max(0.0, time.time() - self._started_at) if self._started_at else 0.0
        totals["running"] = self._running.is_set()
        totals["accounts"] = accounts
        self.emit({"type": "stats", **totals})


__all__ = ["AccountRuntime", "ChannelRuntime", "ClaimGuard", "MinerEngine"]
