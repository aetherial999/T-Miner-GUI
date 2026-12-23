"""Панель журнала: свой журнал у каждого аккаунта + системные сообщения."""

from __future__ import annotations

from typing import Iterable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from .theme import MUTED
from .widgets import ComboBox, LogView, icon_button

Entry = tuple[str, str, float]


class LogPanel(QFrame):
    LEVELS = (
        ("Все сообщения", "DEBUG"),
        ("INFO и выше", "INFO"),
        ("Только предупреждения", "WARNING"),
        ("Только ошибки", "ERROR"),
    )

    accountFilterChanged = Signal(str)
    clearRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.title = QLabel("ЖУРНАЛ")
        self.title.setObjectName("CardTitle")
        header.addWidget(self.title)
        header.addStretch(1)

        self.account_combo = ComboBox()
        self.account_combo.setFixedWidth(190)
        self.account_combo.setToolTip("Журнал выбранного аккаунта или системные сообщения")
        self._manual_choice = False
        header.addWidget(self.account_combo)

        self.level_combo = ComboBox()
        self.level_combo.setFixedWidth(170)
        for label, value in self.LEVELS:
            self.level_combo.addItem(label, value)
        self.level_combo.setCurrentIndex(1)
        header.addWidget(self.level_combo)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Поиск по журналу…")
        self.search_edit.setFixedWidth(200)
        self.search_edit.setClearButtonEnabled(True)
        header.addWidget(self.search_edit)

        clear = icon_button("trash", "Очистить этот журнал", color=MUTED)
        header.addWidget(clear)
        layout.addLayout(header)

        self.view = LogView()
        layout.addWidget(self.view, 1)

        self.account_combo.currentIndexChanged.connect(self._on_account_changed)
        self.level_combo.currentIndexChanged.connect(self._apply_filter)
        self.search_edit.textChanged.connect(self._apply_filter)
        clear.clicked.connect(
            lambda: self.clearRequested.emit(str(self.account_combo.currentData() or ""))
        )

    # --- аккаунты ----------------------------------------------------------

    def set_accounts(self, accounts: Iterable[tuple[str, str]], current_id: str) -> None:
        items = list(accounts)
        signature = tuple(items)
        if signature == getattr(self, "_accounts_signature", None):
            return
        self._accounts_signature = signature
        target = str(self.account_combo.currentData() or "")
        self.account_combo.blockSignals(True)
        self.account_combo.clear()
        self.account_combo.addItem("Все аккаунты", "*")
        for account_id, name in items:
            self.account_combo.addItem(name, account_id)
        self.account_combo.addItem("Системные сообщения", "")
        if target and self.account_combo.findData(target) < 0:
            target = ""
        if not target:
            if current_id and self.account_combo.findData(current_id) >= 0:
                target = current_id
            else:
                target = "*"
        index = self.account_combo.findData(target)
        self.account_combo.setCurrentIndex(max(0, index))
        self.account_combo.blockSignals(False)

    def follow_account(self, account_id: str) -> None:
        """Переключает журнал на аккаунт, если пользователь не выбрал вид вручную."""
        if self._manual_choice:
            return
        index = self.account_combo.findData(account_id)
        if index < 0 or index == self.account_combo.currentIndex():
            return
        self.account_combo.blockSignals(True)
        self.account_combo.setCurrentIndex(index)
        self.account_combo.blockSignals(False)
        self.accountFilterChanged.emit(account_id)

    def current_key(self) -> str:
        return str(self.account_combo.currentData() or "")

    def _on_account_changed(self) -> None:
        self._manual_choice = True
        self.accountFilterChanged.emit(self.current_key())

    # --- фильтры и данные --------------------------------------------------

    def _apply_filter(self) -> None:
        self.view.set_filter(
            str(self.level_combo.currentData()),
            self.search_edit.text(),
        )

    def append_log(self, level: str, message: str, ts: float | None = None) -> None:
        self.view.append_log(level, message, ts)

    def show_entries(self, entries: Iterable[Entry]) -> None:
        self.view.clear_log()
        for level, message, ts in entries:
            self.view.append_log(level, message, ts)
        self._apply_filter()

    def set_limits(self, *, max_entries: int, level: str) -> None:
        self.view.set_limits(max_entries=max_entries, min_level=level, search=self.search_edit.text())
        index = self.level_combo.findData(level)
        if index >= 0:
            self.level_combo.blockSignals(True)
            self.level_combo.setCurrentIndex(index)
            self.level_combo.blockSignals(False)
        self._apply_filter()

    def set_title(self, suffix: str = "") -> None:
        self.title.setText("ЖУРНАЛ" + (f" · {suffix.upper()}" if suffix else ""))

    def clear(self) -> None:
        self.view.clear_log()


__all__ = ["LogPanel"]
