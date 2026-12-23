"""Модели конфигурации и валидация пользовательского ввода."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from .constants import DEFAULT_CLIENT_ID, TV_CLIENT_ID

_LOGIN_RE = re.compile(r"^[a-z0-9_]{2,25}$")
_PROXY_SCHEMES = {"http", "https", "socks4", "socks5", "socks5h"}

# Активные действия майнера. Для каждого можно задать значение:
#   True / False — принудительно включить/выключить на этом уровне;
#   None — наследовать настройку более высокого уровня.
ACTIVE_ACTIONS: tuple[str, ...] = ("claim", "watch", "predictions", "raids", "drops")

ACTION_TITLES: dict[str, str] = {
    "claim": "Бонусы",
    "watch": "Просмотр",
    "predictions": "Прогнозы",
    "raids": "Рейды",
    "drops": "Дропсы",
}

ACTION_DESCRIPTIONS: dict[str, str] = {
    "claim": "Автоматически забирать бонусные сундуки",
    "watch": "Симулировать просмотр и получать пассивные баллы",
    "predictions": "Делать ставки в прогнозах каналов за баллы",
    "raids": "Присоединяться к рейдам стримера (+250 баллов)",
    "drops": "Собирать Twitch Drops на каналах с активными кампаниями",
}

ACTION_SETTING_KEYS: dict[str, str] = {
    "claim": "claim_bonuses",
    "watch": "watch_simulation",
    "predictions": "auto_predictions",
    "raids": "auto_raids",
    "drops": "auto_drops",
}


def parse_tri_state(value: Any) -> bool | None:
    """Разбирает переопределение действия: True/False/None (наследовать)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("", "inherit", "none", "null", "auto"):
        return None
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    return None


def resolve_action(
    channel: "ChannelConfig | None",
    account: "AccountConfig | None",
    settings: "AppSettings",
    action: str,
) -> bool:
    """Итоговое значение действия: канал → аккаунт → общие настройки."""
    if action not in ACTION_SETTING_KEYS:
        raise ValueError(f"Неизвестное действие: {action!r}")
    if channel is not None:
        value = getattr(channel, action, None)
        if value is not None:
            return bool(value)
    if account is not None:
        value = getattr(account, action, None)
        if value is not None:
            return bool(value)
    return bool(getattr(settings, ACTION_SETTING_KEYS[action], False))


class ValidationError(ValueError):
    """Понятная пользователю ошибка ввода."""


def normalize_login(raw: str) -> str:
    """Приводит логин/ссылку Twitch к нижнему регистру."""
    text = (raw or "").strip().lower()
    if not text:
        raise ValidationError("Укажите логин канала.")
    if "twitch.tv/" in text:
        text = text.split("twitch.tv/", 1)[1]
    text = text.split("?", 1)[0].split("#", 1)[0]
    text = text.strip("/").lstrip("@").split("/", 1)[0]
    if not _LOGIN_RE.fullmatch(text):
        raise ValidationError(
            f"Некорректный логин канала: {raw!r}. Ожидается логин Twitch "
            "(латиница, цифры, подчёркивание, 2–25 символов)."
        )
    return text


def split_logins(raw: str) -> list[str]:
    """Разбирает многострочный/списочный ввод в уникальные логины."""
    result: list[str] = []
    seen: set[str] = set()
    for chunk in re.split(r"[\s,;]+", raw or ""):
        if not chunk or chunk.startswith("#"):
            continue
        login = normalize_login(chunk)
        if login not in seen:
            seen.add(login)
            result.append(login)
    return result


def normalize_token(raw: str | None) -> str:
    token = (raw or "").strip().strip('"').strip("'")
    lower = token.lower()
    if lower.startswith("bearer "):
        token = token[7:].strip()
    elif lower.startswith("oauth:"):
        token = token[6:].strip()
    if any(ch.isspace() for ch in token):
        raise ValidationError("OAuth-токен не должен содержать пробелов. Скопируйте cookie auth-token целиком.")
    return token


def normalize_proxy(raw: str | None) -> str:
    """Проверяет прокси. Пустая строка — «без прокси»."""
    text = (raw or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "http://" + text
    parsed = urlsplit(text)
    scheme = parsed.scheme.lower()
    if scheme not in _PROXY_SCHEMES:
        raise ValidationError(
            f"Неподдерживаемая схема прокси: {scheme!r}. Используйте http, https, socks4 или socks5."
        )
    if not parsed.hostname:
        raise ValidationError("В адресе прокси не указан хост.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValidationError("Некорректный порт прокси.") from exc
    if port is None:
        raise ValidationError("В адресе прокси не указан порт (например host:8080).")
    if not 0 < port < 65536:
        raise ValidationError("Порт прокси должен быть в диапазоне 1–65535.")
    return text


def display_proxy(proxy: str) -> str:
    """Скрывает пароль прокси для отображения в интерфейсе."""
    if not proxy:
        return "—"
    parsed = urlsplit(proxy)
    if parsed.password:
        netloc = f"{parsed.username}:***@{parsed.hostname}"
        if parsed.port:
            netloc += f":{parsed.port}"
        return f"{parsed.scheme}://{netloc}"
    return proxy


@dataclass
class ChannelConfig:
    login: str
    enabled: bool = True
    # None — наследовать действие аккаунта/общих настроек.
    claim: bool | None = None
    watch: bool | None = None
    note: str = ""
    priority: int = 0  # 0 — обычный, 1–5 — чем выше, тем важнее для слотов просмотра
    predictions: bool | None = None
    raids: bool | None = None
    drops: bool | None = None
    avatar_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "login": self.login,
            "enabled": self.enabled,
            "actions_schema": 3,
            "claim": self.claim,
            "watch": self.watch,
            "predictions": self.predictions,
            "raids": self.raids,
            "drops": self.drops,
            "note": self.note,
            "priority": self.priority,
            "avatar_url": self.avatar_url,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ChannelConfig":
        login = normalize_login(str(raw.get("login") or ""))
        try:
            priority = int(raw.get("priority") or 0)
        except (TypeError, ValueError):
            priority = 0
        try:
            schema = int(raw.get("actions_schema") or 1)
        except (TypeError, ValueError):
            schema = 1
        if schema >= 2:
            claim = parse_tri_state(raw.get("claim"))
            watch = parse_tri_state(raw.get("watch"))
            predictions = parse_tri_state(raw.get("predictions"))
            raids = parse_tri_state(raw.get("raids"))
            drops = parse_tri_state(raw.get("drops"))
        else:
            # Старый конфиг: claim/watch были булевыми «разрешениями» поверх
            # глобальных настроек. True означал «как глобально» → None.
            claim = False if raw.get("claim", True) is False else None
            watch = False if raw.get("watch", True) is False else None
            predictions = None
            raids = None
            drops = None
        return cls(
            login=login,
            enabled=bool(raw.get("enabled", True)),
            claim=claim,
            watch=watch,
            note=str(raw.get("note") or ""),
            priority=max(0, min(5, priority)),
            predictions=predictions,
            raids=raids,
            drops=drops,
            avatar_url=str(raw.get("avatar_url") or "").strip(),
        )


@dataclass
class AccountConfig:
    id: str
    name: str
    token: str
    channels: list[ChannelConfig] = field(default_factory=list)
    proxy: str = ""
    enabled: bool = True
    # "web" — токен из cookie twitch.tv, "tv" — вход по коду (TV-клиент,
    # не вызывает integrity-check при сборе бонусов).
    auth_type: str = "web"
    # Переопределения активных действий для всех каналов аккаунта.
    claim: bool | None = None
    watch: bool | None = None
    predictions: bool | None = None
    raids: bool | None = None
    drops: bool | None = None
    avatar_url: str = ""

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex[:12]

    def effective_client_id(self, default: str) -> str:
        return TV_CLIENT_ID if self.auth_type == "tv" else default

    def effective_action(
        self, action: str, settings: "AppSettings", channel: ChannelConfig | None = None
    ) -> bool:
        return resolve_action(channel, self, settings, action)

    def find_channel(self, login: str) -> ChannelConfig | None:
        login = login.lower()
        return next((ch for ch in self.channels if ch.login == login), None)

    def channel_logins(self) -> list[str]:
        return [ch.login for ch in self.channels]


@dataclass
class AppSettings:
    # Бонусы
    claim_bonuses: bool = True

    # Просмотр
    watch_simulation: bool = True
    watch_slots: int = 2
    watch_rotate_minutes: float = 0.0

    # Опрос
    points_poll_seconds: float = 45.0
    points_poll_offline_seconds: float = 300.0
    status_poll_seconds: float = 120.0

    # Прогнозы (channel points predictions)
    auto_predictions: bool = False
    prediction_strategy: str = "smart"
    prediction_percent: int = 5
    prediction_max_points: int = 5000

    # Рейды (JoinRaid, обычно +250 баллов на канале назначения)
    auto_raids: bool = True

    # Twitch Drops: смотреть каналы с активными кампаниями и забирать награды
    auto_drops: bool = True

    # Упоминания в чате
    chat_mentions: bool = True

    # Умные повторы вместо паузы на 10 минут
    claim_backoff_base: float = 20.0
    claim_backoff_max: float = 180.0
    device_rotate_after_failures: int = 3
    device_rotate_cooldown_minutes: float = 30.0

    # Сеть
    client_id: str = DEFAULT_CLIENT_ID
    client_version: str = ""
    max_topics_per_connection: int = 40
    language: str = "en"

    # Интерфейс
    ui_language: str = "en"
    show_avatars: bool = True
    minimize_to_tray: bool = False
    start_minimized: bool = False
    autostart_mining: bool = False
    notify_on_claim: bool = False
    log_level: str = "INFO"
    keep_logs: int = 5000

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_bonuses": self.claim_bonuses,
            "watch_simulation": self.watch_simulation,
            "watch_slots": self.watch_slots,
            "watch_rotate_minutes": self.watch_rotate_minutes,
            "points_poll_seconds": self.points_poll_seconds,
            "points_poll_offline_seconds": self.points_poll_offline_seconds,
            "status_poll_seconds": self.status_poll_seconds,
            "claim_backoff_base": self.claim_backoff_base,
            "claim_backoff_max": self.claim_backoff_max,
            "device_rotate_after_failures": self.device_rotate_after_failures,
            "device_rotate_cooldown_minutes": self.device_rotate_cooldown_minutes,
            "auto_predictions": self.auto_predictions,
            "prediction_strategy": self.prediction_strategy,
            "prediction_percent": self.prediction_percent,
            "prediction_max_points": self.prediction_max_points,
            "auto_raids": self.auto_raids,
            "auto_drops": self.auto_drops,
            "chat_mentions": self.chat_mentions,
            "client_id": self.client_id,
            "client_version": self.client_version,
            "max_topics_per_connection": self.max_topics_per_connection,
            "language": self.language,
            "ui_language": self.ui_language,
            "show_avatars": self.show_avatars,
            "minimize_to_tray": self.minimize_to_tray,
            "start_minimized": self.start_minimized,
            "autostart_mining": self.autostart_mining,
            "notify_on_claim": self.notify_on_claim,
            "log_level": self.log_level,
            "keep_logs": self.keep_logs,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "AppSettings":
        def num(key: str, default: float, lo: float, hi: float) -> float:
            try:
                value = float(raw.get(key, default))
            except (TypeError, ValueError):
                value = default
            return max(lo, min(hi, value))

        def integer(key: str, default: int, lo: int, hi: int) -> int:
            try:
                value = int(raw.get(key, default))
            except (TypeError, ValueError):
                value = default
            return max(lo, min(hi, value))

        client_id = str(raw.get("client_id") or "").strip() or DEFAULT_CLIENT_ID
        client_version = str(raw.get("client_version") or "").strip()
        language = str(raw.get("language") or "en").strip() or "en"
        ui_language = str(raw.get("ui_language") or "en").strip().lower()
        if ui_language not in ("ru", "en"):
            ui_language = "en"
        log_level = str(raw.get("log_level") or "INFO").strip().upper()
        if log_level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
            log_level = "INFO"
        prediction_strategy = str(raw.get("prediction_strategy") or "smart").strip().lower()
        if prediction_strategy not in ("smart", "blue", "pink", "odds"):
            prediction_strategy = "smart"

        return cls(
            claim_bonuses=bool(raw.get("claim_bonuses", True)),
            watch_simulation=bool(raw.get("watch_simulation", True)),
            watch_slots=integer("watch_slots", 2, 1, 4),
            watch_rotate_minutes=num("watch_rotate_minutes", 0.0, 0.0, 24 * 60),
            points_poll_seconds=num("points_poll_seconds", 45.0, 15.0, 3600.0),
            points_poll_offline_seconds=num("points_poll_offline_seconds", 300.0, 30.0, 24 * 3600.0),
            status_poll_seconds=num("status_poll_seconds", 120.0, 30.0, 3600.0),
            claim_backoff_base=num("claim_backoff_base", 20.0, 5.0, 600.0),
            claim_backoff_max=num("claim_backoff_max", 180.0, 15.0, 3600.0),
            device_rotate_after_failures=integer("device_rotate_after_failures", 3, 0, 20),
            device_rotate_cooldown_minutes=num("device_rotate_cooldown_minutes", 30.0, 1.0, 24 * 60),
            auto_predictions=bool(raw.get("auto_predictions", False)),
            prediction_strategy=prediction_strategy,
            prediction_percent=integer("prediction_percent", 5, 1, 25),
            prediction_max_points=integer("prediction_max_points", 5000, 100, 5_000_000),
            auto_raids=bool(raw.get("auto_raids", True)),
            auto_drops=bool(raw.get("auto_drops", True)),
            chat_mentions=bool(raw.get("chat_mentions", True)),
            client_id=client_id,
            client_version=client_version,
            max_topics_per_connection=integer("max_topics_per_connection", 40, 5, 50),
            language=language,
            ui_language=ui_language,
            show_avatars=bool(raw.get("show_avatars", True)),
            minimize_to_tray=bool(raw.get("minimize_to_tray", False)),
            start_minimized=bool(raw.get("start_minimized", False)),
            autostart_mining=bool(raw.get("autostart_mining", False)),
            notify_on_claim=bool(raw.get("notify_on_claim", False)),
            log_level=log_level,
            keep_logs=integer("keep_logs", 5000, 200, 50000),
        )


@dataclass
class AppConfig:
    accounts: list[AccountConfig] = field(default_factory=list)
    settings: AppSettings = field(default_factory=AppSettings)
    version: int = 1

    def find_account(self, account_id: str) -> AccountConfig | None:
        return next((acc for acc in self.accounts if acc.id == account_id), None)

    @property
    def all_channels(self) -> list[tuple[AccountConfig, ChannelConfig]]:
        return [(acc, ch) for acc in self.accounts for ch in acc.channels]


__all__ = [
    "ACTIVE_ACTIONS",
    "ACTION_DESCRIPTIONS",
    "ACTION_SETTING_KEYS",
    "ACTION_TITLES",
    "AccountConfig",
    "AppConfig",
    "AppSettings",
    "ChannelConfig",
    "ValidationError",
    "display_proxy",
    "normalize_login",
    "normalize_proxy",
    "normalize_token",
    "parse_tri_state",
    "resolve_action",
    "split_logins",
]
