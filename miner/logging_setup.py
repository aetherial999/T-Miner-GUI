"""Логирование: файл с ротацией + поток событий для GUI."""

from __future__ import annotations

import logging
import logging.handlers
import sys
from typing import Any, Callable

from . import paths

Emit = Callable[[dict[str, Any]], None]


class EventLogHandler(logging.Handler):
    """Превращает записи лога в события ``{"type": "log", ...}`` для GUI."""

    def __init__(self, emit: Emit) -> None:
        super().__init__()
        self._emit = emit
        self._tms = True

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
            # Полный traceback в журнал интерфейса попадает только в режиме DEBUG;
            # при INFO и выше пользователь видит одну понятную строку. В файл на
            # диске traceback пишется всегда (это делает file_handler).
            if record.exc_info and logging.getLogger("miner").isEnabledFor(logging.DEBUG):
                message += "\n" + logging.Formatter().formatException(record.exc_info)
            if record.stack_info and logging.getLogger("miner").isEnabledFor(logging.DEBUG):
                message += "\n" + logging.Formatter().formatStack(record.stack_info)
            account_id = getattr(record, "account_id", None)
            if account_id is None and record.name.startswith("miner.account."):
                account_id = record.name[len("miner.account.") :].split(".", 1)[0]
            self._emit(
                {
                    "type": "log",
                    "level": record.levelname,
                    "message": message,
                    "logger": record.name,
                    "ts": record.created,
                    "account_id": account_id,
                }
            )
        except Exception:  # noqa: BLE001 - логирование не должно падать
            pass


def setup_logging(emit: Emit, level: str = "INFO") -> None:
    paths.ensure_dirs()
    logger = logging.getLogger("miner")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False

    for handler in list(logger.handlers):
        if getattr(handler, "_tms", False):
            logger.removeHandler(handler)
            try:
                handler.close()
            except Exception:  # noqa: BLE001
                pass

    gui_handler = EventLogHandler(emit)
    gui_handler.setLevel(logging.DEBUG)
    logger.addHandler(gui_handler)

    file_handler = logging.handlers.RotatingFileHandler(
        paths.logs_dir() / "miner.log",
        maxBytes=2_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)-8s %(threadName)s %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    file_handler._tms = True  # type: ignore[attr-defined]
    logger.addHandler(file_handler)

    # В оконной сборке stderr может отсутствовать.
    if sys.stderr is not None and not getattr(sys, "frozen", False):
        console = logging.StreamHandler()
        console.setLevel(logging.DEBUG)
        console.setFormatter(logging.Formatter("%(asctime)s %(levelname)-8s %(message)s", datefmt="%H:%M:%S"))
        console._tms = True  # type: ignore[attr-defined]
        logger.addHandler(console)

    logging.getLogger("asyncio").setLevel(logging.WARNING)
    logging.getLogger("aiohttp").setLevel(logging.WARNING)


def set_level(level: str) -> None:
    logging.getLogger("miner").setLevel(getattr(logging, level.upper(), logging.INFO))


__all__ = ["EventLogHandler", "set_level", "setup_logging"]
