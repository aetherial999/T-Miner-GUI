"""Локальное состояние «устройства» и веб-сессии Twitch.

Twitch привязывает Client-Integrity и Spade-события к идентификаторам
устройства/сессии, поэтому они генерируются один раз и хранятся в
``data/state/<account_id>.json``. Секретов здесь нет.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
from dataclasses import asdict, dataclass, fields
from pathlib import Path

logger = logging.getLogger(__name__)

_WRITE_LOCK = threading.Lock()


@dataclass
class SessionState:
    device_id: str
    app_session_id: str
    page_session_id: str
    tab_session_id: str
    benchmark_session_id: str
    benchmark_server_id: str
    localstorage_device_id: str
    client_version: str | None = None
    client_version_fetched_at: float = 0.0
    device_rotated_at: float = 0.0


def _token_hex(nbytes: int) -> str:
    return secrets.token_hex(nbytes)


def new_session_state() -> SessionState:
    device_id = _token_hex(16)  # 32 hex-символа, как у веб-клиента
    return SessionState(
        device_id=device_id,
        app_session_id=_token_hex(16),  # 32 hex-символа, как client_session у веб-клиента
        page_session_id=_token_hex(8),
        tab_session_id=_token_hex(8),
        benchmark_session_id=_token_hex(8),
        benchmark_server_id=_token_hex(16),
        localstorage_device_id=device_id[:16],
    )


def rotate_device(state: SessionState) -> None:
    """Новая «веб-сессия»: помогает, если Twitch привязал integrity к устройству."""
    fresh = new_session_state()
    for f in fields(SessionState):
        if f.name in ("client_version", "client_version_fetched_at", "device_rotated_at"):
            continue
        setattr(state, f.name, getattr(fresh, f.name))
    state.device_rotated_at = time.time()


def _sanitize_state(raw: dict) -> SessionState:
    fresh = new_session_state()
    values: dict[str, object] = {}
    for f in fields(SessionState):
        value = raw.get(f.name)
        default = getattr(fresh, f.name)
        if f.name in ("client_version",):
            values[f.name] = value if isinstance(value, str) and value else None
        elif f.name in ("client_version_fetched_at", "device_rotated_at"):
            values[f.name] = float(value) if isinstance(value, (int, float)) else default
        elif isinstance(value, str) and value:
            values[f.name] = value
        else:
            values[f.name] = default
    app_session_id = values.get("app_session_id")
    if not isinstance(app_session_id, str) or len(app_session_id) < 32:
        values["app_session_id"] = _token_hex(16)
    return SessionState(**values)  # type: ignore[arg-type]


def save_session_state(state: SessionState, data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "state.json"
    tmp = data_dir / f"state.json.tmp-{os.getpid()}-{time.time_ns()}"
    with _WRITE_LOCK:
        try:
            tmp.write_text(json.dumps(asdict(state), ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:
            logger.debug("Не удалось сохранить состояние сессии %s: %s", path, exc)
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_session_state(data_dir: Path) -> SessionState:
    path = data_dir / "state.json"
    state: SessionState | None = None
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                state = _sanitize_state(raw)
        except (OSError, ValueError) as exc:
            logger.warning("Не удалось прочитать %s (%s) — создаю новое состояние сессии", path, exc)
    if state is None:
        state = new_session_state()
        save_session_state(state, data_dir)
    return state


__all__ = [
    "SessionState",
    "load_session_state",
    "new_session_state",
    "rotate_device",
    "save_session_state",
]
