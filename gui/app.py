"""Запуск GUI-приложения."""

from __future__ import annotations

import ctypes
import logging
import os
import queue
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QMessageBox

from miner import __version__, paths
from miner.config_store import ConfigError, load_config
from miner.logging_setup import setup_logging
from miner.models import AppConfig

from . import i18n
from .icons import app_icon
from .main_window import MainWindow
from .theme import (
    BG,
    BG_ELEV,
    BORDER,
    CARD,
    DIM,
    MUTED,
    PURPLE,
    PURPLE_DARK,
    TEXT,
    stylesheet,
)

log = logging.getLogger("miner.ui")


def _dark_palette() -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BG))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Base, QColor(BG_ELEV))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(CARD))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(CARD))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Button, QColor(CARD))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.BrightText, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.Link, QColor(PURPLE))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(PURPLE_DARK))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(DIM))
    palette.setColor(QPalette.ColorRole.Mid, QColor(BORDER))
    palette.setColor(QPalette.ColorRole.Dark, QColor(BG_ELEV))
    palette.setColor(QPalette.ColorRole.Light, QColor(BORDER))
    disabled = QPalette.ColorGroup.Disabled
    palette.setColor(disabled, QPalette.ColorRole.Text, QColor(DIM))
    palette.setColor(disabled, QPalette.ColorRole.ButtonText, QColor(DIM))
    palette.setColor(disabled, QPalette.ColorRole.WindowText, QColor(DIM))
    return palette


def _set_app_user_model_id() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TMiner.1.0")
    except Exception:  # noqa: BLE001
        pass


def main(argv: list[str] | None = None) -> int:
    _set_app_user_model_id()
    if hasattr(QGuiApplication, "setHighDpiScaleFactorRoundingPolicy"):
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )

    app = QApplication(sys.argv if argv is None else argv)
    app.setApplicationName("T-Miner")
    app.setApplicationDisplayName("T-Miner")
    app.setOrganizationName("TMiner")
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    app.setPalette(_dark_palette())
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(stylesheet())
    app.setWindowIcon(app_icon())

    paths.ensure_dirs()
    events: queue.Queue = queue.Queue()

    try:
        config = load_config()
    except ConfigError as exc:
        log.error("Ошибка конфигурации: %s", exc)
        QMessageBox.warning(None, "Конфигурация", f"{exc}\n\nБудет создана новая конфигурация.")
        config = AppConfig()

    setup_logging(events.put, config.settings.log_level)
    i18n.install(app)
    i18n.set_language(config.settings.ui_language)
    log.info(
        "T-Miner %s запущен. Данные: %s",
        __version__,
        paths.data_dir(),
    )

    window = MainWindow(config, events)
    if config.settings.start_minimized and window.tray is not None:
        window.hide()
    else:
        window.show()

    try:
        return app.exec()
    finally:
        log.info("Приложение завершено")


__all__ = ["main"]
