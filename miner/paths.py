"""Пути приложения: конфиг, состояние, логи.

По умолчанию данные лежат в ``%APPDATA%\\TMiner`` (Windows) или
``~/.config/TMiner``. Если рядом с exe/проектом есть файл
``portable.flag``, используется переносимый режим — папка ``data`` рядом с exe.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "TMiner"


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def app_root() -> Path:
    """Папка приложения (рядом с exe в сборке или корень проекта)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return _project_root()


def is_portable() -> bool:
    return (app_root() / "portable.flag").exists()


def _base_dir() -> Path:
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base)


def data_dir() -> Path:
    if is_portable():
        return app_root() / "data"
    return _base_dir() / APP_DIR_NAME


def config_path() -> Path:
    return data_dir() / "config.json"


def states_dir() -> Path:
    return data_dir() / "state"


def logs_dir() -> Path:
    return data_dir() / "logs"


def ensure_dirs() -> None:
    for path in (data_dir(), states_dir(), logs_dir()):
        path.mkdir(parents=True, exist_ok=True)


__all__ = [
    "APP_DIR_NAME",
    "app_root",
    "config_path",
    "data_dir",
    "ensure_dirs",
    "is_portable",
    "logs_dir",
    "states_dir",
]
