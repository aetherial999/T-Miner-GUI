"""Окно упоминаний в чате: кто, когда, где и что написал."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .theme import GREEN, MUTED, PURPLE_LIGHT, TEXT
from .widgets import make_button


class MentionsDialog(QDialog):
    openRequested = Signal(str)
    clearRequested = Signal()

    COLUMNS = ("ВРЕМЯ", "АККАУНТ", "КАНАЛ", "КТО", "СООБЩЕНИЕ")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Упоминания в чате")
        self.setModal(False)
        self.resize(920, 520)
        self._items: list[dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        title = QLabel("Упоминания в чате")
        title.setObjectName("SectionTitle")
        root.addWidget(title)
        self.subtitle = QLabel("Пока пусто — как только вас упомянут, сообщение появится здесь.")
        self.subtitle.setObjectName("Muted")
        self.subtitle.setWordWrap(True)
        root.addWidget(self.subtitle)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(self._open_selected)
        root.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.count_label = QLabel("0 упоминаний")
        self.count_label.setObjectName("Dim")
        row.addWidget(self.count_label)
        row.addStretch(1)
        open_button = make_button("Открыть канал", icon_name="play")
        open_button.clicked.connect(self._open_selected)
        row.addWidget(open_button)
        clear_button = make_button("Очистить", icon_name="trash", variant="ghost")
        clear_button.clicked.connect(self.clearRequested.emit)
        row.addWidget(clear_button)
        close_button = make_button("Закрыть", variant="primary")
        close_button.clicked.connect(self.close)
        row.addWidget(close_button)
        root.addLayout(row)

    def set_mentions(self, items: Iterable[dict[str, Any]]) -> None:
        self._items = list(items)
        self.table.setRowCount(0)
        for item in self._items:
            self._append_row(item)
        self._update_count()

    def add_mention(self, item: dict[str, Any]) -> None:
        self._items.append(item)
        self._append_row(item, row=0)
        self._update_count()

    def clear_mentions(self) -> None:
        self._items.clear()
        self.table.setRowCount(0)
        self._update_count()

    def _append_row(self, item: dict[str, Any], row: int | None = None) -> None:
        if row is None:
            row = self.table.rowCount()
            self.table.insertRow(row)
        ts = float(item.get("ts") or 0.0)
        when = datetime.fromtimestamp(ts).strftime("%d.%m %H:%M:%S") if ts else "—"
        values = (
            when,
            str(item.get("account_name") or item.get("account_id") or "—"),
            f"#{item.get('channel') or '?'}",
            f"@{item.get('login') or '?'}",
            str(item.get("message") or ""),
        )
        for column, value in enumerate(values):
            cell = QTableWidgetItem(value)
            cell.setToolTip(value)
            if column == 0:
                cell.setForeground(QColor(MUTED))
            elif column == 2:
                cell.setForeground(QColor(GREEN))
            elif column == 3:
                font = QFont()
                font.setBold(True)
                cell.setFont(font)
                cell.setForeground(QColor(PURPLE_LIGHT))
            else:
                cell.setForeground(QColor(TEXT))
            self.table.setItem(row, column, cell)
        self.table.setRowHeight(row, 34)

    def _update_count(self) -> None:
        count = len(self._items)
        if count:
            self.subtitle.setText(
                "Двойной клик по строке открывает канал на Twitch. "
                "Показаны последние упоминания за текущий запуск."
            )
            self.count_label.setText(f"{count} {_mentions_word(count)}")
        else:
            self.subtitle.setText("Пока пусто — как только вас упомянут, сообщение появится здесь.")
            self.count_label.setText("0 упоминаний")

    def _open_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        item = self.table.item(row, 2)
        if item is not None:
            channel = item.text().lstrip("#")
            if channel:
                self.openRequested.emit(channel)


def _mentions_word(count: int) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return "упоминание"
    if 2 <= count % 10 <= 4 and not (12 <= count % 100 <= 14):
        return "упоминания"
    return "упоминаний"


__all__ = ["MentionsDialog"]