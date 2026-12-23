"""Загрузка и сохранение конфигурации (JSON, атомарная запись)."""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Any

from . import paths
from .models import (
    AccountConfig,
    AppConfig,
    AppSettings,
    ChannelConfig,
    ValidationError,
    normalize_proxy,
    parse_tri_state,
)
from .security import protect_token, unprotect_token

logger = logging.getLogger(__name__)

CONFIG_VERSION = 4


class ConfigError(Exception):
    """Не удалось прочитать/сохранить конфигурацию."""


def _load_accounts(raw_accounts: Any) -> list[AccountConfig]:
    if not isinstance(raw_accounts, list):
        return []
    accounts: list[AccountConfig] = []
    used_ids: set[str] = set()
    for item in raw_accounts:
        if not isinstance(item, dict):
            continue
        token = unprotect_token(item.get("token"))
        try:
            channels_raw = item.get("channels")
            channels: list[ChannelConfig] = []
            seen: set[str] = set()
            if isinstance(channels_raw, list):
                for ch in channels_raw:
                    if not isinstance(ch, dict):
                        continue
                    try:
                        channel = ChannelConfig.from_dict(ch)
                    except ValidationError as exc:
                        logger.warning("Пропускаю некорректный канал в конфиге: %s", exc)
                        continue
                    if channel.login not in seen:
                        seen.add(channel.login)
                        channels.append(channel)
            account_id = str(item.get("id") or "").strip() or AccountConfig.new_id()
            while account_id in used_ids:
                account_id = AccountConfig.new_id()
            used_ids.add(account_id)
            name = str(item.get("name") or "").strip() or "Аккаунт"
            try:
                proxy = normalize_proxy(str(item.get("proxy") or ""))
            except ValidationError as exc:
                logger.warning("Некорректный прокси аккаунта в конфиге: %s", exc)
                proxy = ""
            accounts.append(
                AccountConfig(
                    id=account_id,
                    name=name,
                    token=token,
                    channels=channels,
                    proxy=proxy,
                    enabled=bool(item.get("enabled", True)),
                    auth_type="tv" if str(item.get("auth_type") or "") == "tv" else "web",
                    claim=parse_tri_state(item.get("claim")),
                    watch=parse_tri_state(item.get("watch")),
                    predictions=parse_tri_state(item.get("predictions")),
                    raids=parse_tri_state(item.get("raids")),
                    drops=parse_tri_state(item.get("drops")),
                    avatar_url=str(item.get("avatar_url") or "").strip(),
                )
            )
        except Exception as exc:  # noqa: BLE001 - конфиг не должен ронять приложение
            logger.warning("Не удалось разобрать аккаунт из конфига: %s", exc)
    return accounts


def load_config(path: Path | None = None) -> AppConfig:
    target = path or paths.config_path()
    if not target.exists():
        return AppConfig()
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        backup = target.with_suffix(f".broken-{int(time.time())}.json")
        try:
            shutil.copy2(target, backup)
        except OSError:
            pass
        raise ConfigError(
            f"Не удалось прочитать конфигурацию {target}: {exc}. "
            f"Повреждённый файл сохранён как {backup.name}."
        ) from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"Конфигурация {target} повреждена: ожидался JSON-объект.")
    settings_raw = raw.get("settings")
    settings = AppSettings.from_dict(settings_raw if isinstance(settings_raw, dict) else {})
    try:
        raw_version = int(raw.get("version") or 1)
    except (TypeError, ValueError):
        raw_version = 1
    if raw_version < 2:
        # Версия 2: новые рекомендуемые значения по умолчанию — 2 слота
        # просмотра и без смены канала в слоте (0 минут).
        settings.watch_slots = 2
        settings.watch_rotate_minutes = 0.0
    if raw_version < 3:
        # Версия 3: английский язык интерфейса по умолчанию. В старых версиях
        # язык не сохранялся как пользовательский выбор, поэтому мигрируем один раз.
        settings.ui_language = "en"
    if raw_version < 4:
        # Версия 4: уведомление о получении бонуса выключено по умолчанию.
        settings.notify_on_claim = False
    return AppConfig(
        accounts=_load_accounts(raw.get("accounts")),
        settings=settings,
        version=CONFIG_VERSION,
    )


def config_to_dict(config: AppConfig) -> dict[str, Any]:
    accounts: list[dict[str, Any]] = []
    for acc in config.accounts:
        accounts.append(
            {
                "id": acc.id,
                "name": acc.name,
                "enabled": acc.enabled,
                "token": protect_token(acc.token),
                "proxy": acc.proxy,
                "auth_type": acc.auth_type,
                "claim": acc.claim,
                "watch": acc.watch,
                "predictions": acc.predictions,
                "raids": acc.raids,
                "drops": acc.drops,
                "avatar_url": acc.avatar_url,
                "channels": [ch.to_dict() for ch in acc.channels],
            }
        )
    return {
        "version": CONFIG_VERSION,
        "settings": config.settings.to_dict(),
        "accounts": accounts,
    }


def save_config(config: AppConfig, path: Path | None = None) -> None:
    target = path or paths.config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = config_to_dict(config)
    tmp = target.with_name(f"{target.name}.tmp-{os.getpid()}-{time.time_ns()}")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, target)
    except OSError as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise ConfigError(f"Не удалось сохранить конфигурацию {target}: {exc}") from exc
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass


def export_config(config: AppConfig, path: Path) -> None:
    """Экспорт без токенов — безопасно передавать/хранить в облаке."""
    payload = config_to_dict(config)
    for account in payload["accounts"]:
        account["token"] = ""
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


__all__ = [
    "CONFIG_VERSION",
    "ConfigError",
    "config_to_dict",
    "export_config",
    "load_config",
    "save_config",
]
