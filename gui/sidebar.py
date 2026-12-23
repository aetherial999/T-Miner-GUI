"""Боковая панель со списком аккаунтов."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from miner import __version__
from miner.models import AccountConfig

from .icons import icon
from .theme import DIM, MUTED, PURPLE, RED
from .widgets import AccountRow, make_button


class Sidebar(QFrame):
    accountSelected = Signal(str)
    addRequested = Signal()
    editRequested = Signal(str)
    deleteRequested = Signal(str)
    checkRequested = Signal(str)
    actionsResetRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(296)
        self._running = False
        self._current_id: str | None = None
        self._accounts: list[AccountConfig] = []
        self._rows: dict[str, AccountRow] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 16, 14, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("АККАУНТЫ")
        title.setObjectName("CardTitle")
        header.addWidget(title)
        header.addStretch(1)
        self._count = QLabel("0")
        self._count.setObjectName("Dim")
        header.addWidget(self._count)
        layout.addLayout(header)

        self.list = QListWidget()
        self.list.setObjectName("Accounts")
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.currentItemChanged.connect(self._on_current_changed)
        self.list.customContextMenuRequested.connect(self._show_menu)
        layout.addWidget(self.list, 1)

        self.add_button = make_button("Добавить аккаунт", icon_name="plus", variant="primary")
        self.add_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.add_button.clicked.connect(self.addRequested.emit)
        layout.addWidget(self.add_button)

        hint = QLabel("Токены шифруются Windows · настройки внутри приложения")
        hint.setObjectName("Dim")
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet(f"color: {DIM}; font-size: 8pt;")
        layout.addWidget(hint)

        version = QLabel(f"T-Miner {__version__}")
        version.setObjectName("Dim")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        version.setStyleSheet(f"color: {DIM}; font-size: 8pt;")
        layout.addWidget(version)

    # --- обновление --------------------------------------------------------

    def refresh(
        self,
        accounts: list[AccountConfig],
        statuses: dict[str, dict[str, Any]],
        stats: dict[str, dict[str, Any]],
        balances: dict[str, int],
        current_id: str | None,
        *,
        active: dict[str, list[str]] | None = None,
        show_avatars: bool = True,
    ) -> None:
        active = active or {}
        self._accounts = accounts
        self._current_id = current_id
        self._count.setText(str(len(accounts)))

        self.list.blockSignals(True)
        self.list.clear()
        self._rows.clear()
        for account in accounts:
            status = statuses.get(account.id, {})
            state = str(status.get("status") or "offline")
            user = status.get("user") or {}
            login = user.get("login") if isinstance(user, dict) else None
            avatar_url = (
                str(user.get("avatar_url") or "") if isinstance(user, dict) else ""
            ) or str(getattr(account, "avatar_url", "") or "")
            channels = len(account.channels)
            if login:
                subtitle = f"@{login}"
            elif state == "auth_error":
                subtitle = "Нужно обновить токен"
            elif state == "error":
                subtitle = "Ошибка подключения"
            else:
                subtitle = f"{channels} {_channels_word(channels)}"
            balance = balances.get(account.id, 0)
            points_text = f"{balance:,}".replace(",", " ") if balance else ""
            active_logins = active.get(account.id, [])
            if not account.enabled:
                indicator = "disabled"
            elif state in ("auth_error", "error"):
                indicator = "error"
            elif state in ("starting", "stopping", "device_rotated"):
                indicator = "warning"
            elif state in ("running", "online"):
                indicator = "active"
            else:
                indicator = "idle"
            row = AccountRow()
            row.update_view(
                account.name,
                subtitle,
                state,
                points_text,
                active_logins,
                indicator=indicator,
                avatar_url=avatar_url,
                show_avatar=show_avatars,
            )
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, 68))
            item.setData(Qt.ItemDataRole.UserRole, account.id)
            mode = "вход через Twitch (код)" if account.auth_type == "tv" else "токен из браузера"
            tooltip = f"{account.name}\n{mode}\nканалов: {channels}"
            if active_logins:
                tooltip += "\nсейчас смотрю: " + ", ".join(f"@{login}" for login in active_logins)
            item.setToolTip(tooltip)
            self.list.addItem(item)
            self.list.setItemWidget(item, row)
            self._rows[account.id] = row
            if account.id == current_id:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)

    def set_running(self, running: bool) -> None:
        self._running = running
        self.add_button.setEnabled(not running)

    def select(self, account_id: str) -> None:
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == account_id:
                self.list.setCurrentItem(item)
                return

    # --- события -----------------------------------------------------------

    def _on_current_changed(self, current: QListWidgetItem | None, _previous) -> None:
        if current is None:
            return
        account_id = current.data(Qt.ItemDataRole.UserRole)
        if account_id:
            self._current_id = str(account_id)
            self.accountSelected.emit(str(account_id))

    def _show_menu(self, pos: QPoint) -> None:
        item = self.list.itemAt(pos)
        if item is None:
            return
        account_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        menu = QMenu(self)
        check = menu.addAction(icon("refresh", MUTED), "Проверить токен")
        check.triggered.connect(lambda: self.checkRequested.emit(account_id))
        menu.addSeparator()
        edit = menu.addAction(icon("edit", MUTED), "Редактировать аккаунт…")
        edit.setEnabled(not self._running)
        edit.triggered.connect(lambda: self.editRequested.emit(account_id))
        reset = menu.addAction(icon("refresh", MUTED), "Сбросить действия аккаунта")
        reset.setToolTip("Вернуть «Как в общих настройках» для всех действий аккаунта")
        reset.setEnabled(not self._running)
        reset.triggered.connect(lambda: self.actionsResetRequested.emit(account_id))
        delete = menu.addAction(icon("trash", RED), "Удалить аккаунт…")
        delete.setEnabled(not self._running)
        delete.triggered.connect(lambda: self.deleteRequested.emit(account_id))
        menu.exec(self.list.viewport().mapToGlobal(pos))


def _channels_word(count: int) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return "канал"
    if 2 <= count % 10 <= 4 and not (12 <= count % 100 <= 14):
        return "канала"
    return "каналов"


__all__ = ["Sidebar"]
