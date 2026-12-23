from __future__ import annotations

import logging
import socket
import sys

import aiohttp

from miner import paths
from miner.gql import TwitchError
from miner.logging_setup import EventLogHandler, set_level, setup_logging
from miner.net import is_network_error, network_error_label


def _reset_error(message: str = "Удаленный компьютер отклонил это сетевое подключение") -> ConnectionResetError:
    return ConnectionResetError(10054, message)


def test_is_network_error_detects_direct_and_wrapped_errors() -> None:
    reset = _reset_error()
    assert is_network_error(reset) is True
    assert network_error_label(reset) == "соединение сброшено"

    wrapped = TwitchError("Сетевая ошибка при запросе к Twitch GQL: [WinError 10054] ...")
    wrapped.__cause__ = reset
    assert is_network_error(wrapped) is True
    assert network_error_label(wrapped) == "соединение сброшено"

    assert is_network_error(aiohttp.ServerDisconnectedError()) is True
    assert network_error_label(aiohttp.ServerDisconnectedError()) == "сервер разорвал соединение"
    assert is_network_error(socket.gaierror()) is True
    assert network_error_label(socket.gaierror()) == "не удалось найти сервер"

    # Контекст исключения тоже учитывается.
    try:
        try:
            raise _reset_error()
        except ConnectionResetError:
            raise TwitchError("Сетевая ошибка")
    except TwitchError as exc:
        assert is_network_error(exc) is True
        assert network_error_label(exc) == "соединение сброшено"

    assert is_network_error(ValueError("не сеть")) is False
    assert is_network_error(None) is False
    assert network_error_label(ValueError("x")) == "сетевая ошибка"


def _error_record() -> logging.LogRecord:
    try:
        raise _reset_error()
    except ConnectionResetError:
        exc_info = sys.exc_info()
    return logging.LogRecord(
        "miner.engine",
        logging.ERROR,
        __file__,
        1,
        "[ОШИБКА] Потеряно соединение с Twitch (%s). Переподключение через %d с…",
        ("соединение сброшено", 5),
        exc_info,
    )


def test_event_log_handler_hides_traceback_at_info_and_shows_at_debug() -> None:
    events: list[dict] = []
    handler = EventLogHandler(events.append)
    logger = logging.getLogger("miner")
    old_level = logger.level
    try:
        logger.setLevel(logging.INFO)
        handler.emit(_error_record())
        message = events[-1]["message"]
        assert message == (
            "[ОШИБКА] Потеряно соединение с Twitch (соединение сброшено). "
            "Переподключение через 5 с…"
        )
        assert "Traceback" not in message
        assert "WinError" not in message
        assert "\n" not in message

        logger.setLevel(logging.DEBUG)
        handler.emit(_error_record())
        message = events[-1]["message"]
        assert message.startswith("[ОШИБКА] Потеряно соединение с Twitch")
        assert "Traceback (most recent call last)" in message
        assert "ConnectionResetError" in message
    finally:
        logger.setLevel(old_level)


def test_setup_logging_keeps_traceback_only_in_file(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(paths, "ensure_dirs", lambda: None)
    monkeypatch.setattr(paths, "logs_dir", lambda: tmp_path)
    events: list[dict] = []
    logger = logging.getLogger("miner")
    old_level = logger.level
    old_propagate = logger.propagate
    asyncio_logger = logging.getLogger("asyncio")
    aiohttp_logger = logging.getLogger("aiohttp")
    old_asyncio_level = asyncio_logger.level
    old_aiohttp_level = aiohttp_logger.level
    try:
        setup_logging(events.append, "INFO")
        engine_log = logging.getLogger("miner.engine")
        try:
            raise _reset_error()
        except ConnectionResetError:
            engine_log.error(
                "[ОШИБКА] Потеряно соединение с Twitch (%s). Переподключение через 5 с…",
                "соединение сброшено",
                exc_info=True,
            )

        assert len(events) == 1
        message = events[0]["message"]
        assert "Traceback" not in message
        assert "WinError" not in message
        assert message == (
            "[ОШИБКА] Потеряно соединение с Twitch (соединение сброшено). "
            "Переподключение через 5 с…"
        )

        content = (tmp_path / "miner.log").read_text(encoding="utf-8")
        assert "[ОШИБКА] Потеряно соединение с Twitch" in content
        assert "Traceback (most recent call last)" in content
        assert "ConnectionResetError" in content

        # При уровне DEBUG traceback попадает и в журнал интерфейса.
        events.clear()
        set_level("DEBUG")
        try:
            raise _reset_error()
        except ConnectionResetError:
            engine_log.error("Отладка сетевой ошибки", exc_info=True)
        assert len(events) == 1
        assert "Traceback (most recent call last)" in events[0]["message"]
    finally:
        for handler in list(logger.handlers):
            if getattr(handler, "_tms", False):
                logger.removeHandler(handler)
                try:
                    handler.close()
                except Exception:  # noqa: BLE001
                    pass
        logger.setLevel(old_level)
        logger.propagate = old_propagate
        asyncio_logger.setLevel(old_asyncio_level)
        aiohttp_logger.setLevel(old_aiohttp_level)
