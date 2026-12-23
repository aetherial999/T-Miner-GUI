"""Таблица каналов с пустым состоянием и контекстным меню."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QModelIndex, QPoint, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QMenu,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from miner.models import (
    ACTIVE_ACTIONS,
    ACTION_TITLES,
    AccountConfig,
    AppSettings,
    ChannelConfig,
    resolve_action,
)

from .avatars import avatar_store
from .icons import icon
from .theme import BLUE, GREEN, MUTED, PURPLE, RED
from .widgets import (
    ACTION_VISUALS,
    ActionsDelegate,
    ChannelFilterProxy,
    ChannelNameDelegate,
    ChannelTableModel,
    EmptyState,
)


class ChannelTableView(QWidget):
    addRequested = Signal()
    bulkRequested = Signal()
    editRequested = Signal(str, str)  # account_id, login
    deleteRequested = Signal(str, str)  # account_id, login
    claimRequested = Signal(str, str)  # account_id, login
    statsRequested = Signal(str, str)  # account_id, login
    refreshRequested = Signal(str, str)  # account_id, login ("" — все)
    priorityChangeRequested = Signal(list, int)  # [(account_id, login)], 0..5
    actionsChangeRequested = Signal(list, str, bool)  # [(account_id, login)], action, on
    actionsResetRequested = Signal(list)  # [(account_id, login)]
    openRequested = Signal(str)  # login
    emptyAddRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._account: AccountConfig | None = None
        self._settings: AppSettings = AppSettings()
        self._running = False
        self._sort_column = 2
        self._sort_order = Qt.SortOrder.AscendingOrder

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.stack = QStackedWidget()
        root.addWidget(self.stack)

        self.model = ChannelTableModel()
        self.proxy = ChannelFilterProxy()
        self.proxy.setSourceModel(self.model)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setItemDelegateForColumn(0, ChannelNameDelegate(self.table))
        actions_column = next(
            i for i, spec in enumerate(ChannelTableModel.COLUMNS) if spec[0] == "actions"
        )
        self.table.setItemDelegateForColumn(actions_column, ActionsDelegate(self.table))
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.setMouseTracking(True)
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.verticalHeader().setMinimumSectionSize(48)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setMinimumSectionSize(70)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for column in range(1, len(ChannelTableModel.COLUMNS)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in {1: 86, 2: 146, 3: 102, 4: 104, 5: 132}.items():
            self.table.setColumnWidth(column, width)
        self.table.sortByColumn(2, Qt.SortOrder.AscendingOrder)
        header.sortIndicatorChanged.connect(self._remember_sort)

        self.stack.addWidget(self.table)

        self.empty = EmptyState(
            "Каналы не добавлены",
            "Добавьте каналы Twitch, чтобы собирать бонусные сундуки и баллы за просмотр.",
            button_text="Добавить канал",
            icon_name="gem",
        )
        assert self.empty.button is not None
        self.empty.button.clicked.connect(self.emptyAddRequested.emit)
        self.stack.addWidget(self.empty)

        self.table.doubleClicked.connect(self._on_double_click)
        self.table.customContextMenuRequested.connect(self._show_menu)
        avatar_store().loaded.connect(self._on_avatar_changed)
        avatar_store().failed.connect(self._on_avatar_changed)

    def _on_avatar_changed(self, _url: str) -> None:
        self.table.viewport().update()

    # --- данные ------------------------------------------------------------

    def set_account(
        self,
        account: AccountConfig | None,
        states: dict[tuple[str, str], dict[str, Any]],
        settings: AppSettings | None = None,
    ) -> None:
        self._account = account
        settings = settings or AppSettings()
        self._settings = settings
        if account is None:
            self.model.set_rows([])
            self.stack.setCurrentIndex(1)
            self.empty.set_text(
                "Добро пожаловать",
                "Добавьте аккаунт Twitch: вставьте OAuth-токен и список каналов. "
                "Всё настроится прямо здесь, без файлов и консоли.",
            )
            if self.empty.button is not None:
                self.empty.button.setText("Добавить аккаунт")
            return

        rows: list[dict[str, Any]] = []
        for channel in account.channels:
            row = self._placeholder_row(account, channel, settings)
            runtime = states.get((account.id, channel.login))
            if runtime:
                row.update(runtime)
                if not row.get("avatar_url"):
                    row["avatar_url"] = channel.avatar_url
                row["show_avatars"] = bool(settings.show_avatars)
                row["enabled"] = channel.enabled
                row["priority"] = channel.priority
            row.update(self._action_flags(account, channel, settings))
            rows.append(row)
        self.model.set_rows(rows)
        self.table.sortByColumn(self._sort_column, self._sort_order)

        if rows:
            self.stack.setCurrentIndex(0)
        else:
            self.stack.setCurrentIndex(1)
            self.empty.set_text(
                "В аккаунте нет каналов",
                "Добавьте хотя бы один канал — по одному или сразу списком. "
                "Для каждого канала можно указать заметку и приоритет просмотра.",
            )
            if self.empty.button is not None:
                self.empty.button.setText("Добавить канал")

    def update_channel(self, event: dict[str, Any]) -> None:
        if self._account is None or event.get("account_id") != self._account.id:
            return
        if not self.model.update_row(event):
            self.set_account(self._account, {}, self._settings)

    def remove_channel(self, login: str) -> None:
        if self._account is None:
            return
        self.model.remove_row(self._account.id, login)
        if self.model.rowCount() == 0:
            self.set_account(self._account, {}, self._settings)

    def set_search(self, text: str) -> None:
        self.proxy.set_search(text)

    def set_running(self, running: bool) -> None:
        self._running = running

    def set_sort(self, column: int, order: Qt.SortOrder) -> None:
        self._sort_column = column
        self._sort_order = order
        self.table.sortByColumn(column, order)

    def _remember_sort(self, column: int, order: Qt.SortOrder) -> None:
        self._sort_column = column
        self._sort_order = order

    # --- помощники ---------------------------------------------------------

    def _action_flags(
        self, account: AccountConfig, channel: ChannelConfig, settings: AppSettings
    ) -> dict[str, bool]:
        return {
            f"{action}_enabled": resolve_action(channel, account, settings, action)
            for action in ACTIVE_ACTIONS
        }

    def _placeholder_row(
        self, account: AccountConfig, channel: ChannelConfig, settings: AppSettings
    ) -> dict[str, Any]:
        row: dict[str, Any] = {
            "type": "channel",
            "account_id": account.id,
            "login": channel.login,
            "display_name": channel.login,
            "channel_id": "",
            "avatar_url": channel.avatar_url,
            "show_avatars": bool(settings.show_avatars),
            "enabled": channel.enabled,
            "priority": channel.priority,
            "live": False,
            "stream_id": None,
            "viewers": None,
            "drops_available": None,
            "game": "",
            "balance": None,
            "points_available": None,
            "claim_available": False,
            "claim_retry_in": 0,
            "claim_next_at": 0,
            "claim_failures": 0,
            "claim_error": "",
            "watching": False,
            "watch_minutes": 0,
            "not_found": False,
            "last_error": "",
        }
        row.update(self._action_flags(account, channel, settings))
        return row

    def selected_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        seen: set[int] = set()
        for index in self.table.selectionModel().selectedRows():
            source = self.proxy.mapToSource(index)
            if source.row() in seen:
                continue
            seen.add(source.row())
            row = self.model.row_at(source)
            if row:
                rows.append(row)
        return rows

    def _row_from_index(self, index: QModelIndex) -> dict[str, Any] | None:
        if not index.isValid():
            return None
        return self.model.row_at(self.proxy.mapToSource(index))

    # --- события -----------------------------------------------------------

    def _on_double_click(self, index: QModelIndex) -> None:
        row = self._row_from_index(index)
        if row and not self._running:
            self.editRequested.emit(str(row.get("account_id")), str(row.get("login")))

    def _show_menu(self, pos: QPoint) -> None:
        index = self.table.indexAt(pos)
        row = self._row_from_index(index)
        selected = self.selected_rows()
        if row is not None and row not in selected:
            self.table.selectRow(index.row())
            selected = [row]
        if not selected and row is None:
            menu = QMenu(self)
            add = menu.addAction(icon("plus", PURPLE), "Добавить канал…")
            bulk = menu.addAction(icon("plus", MUTED), "Добавить списком…")
            add.triggered.connect(self.addRequested.emit)
            bulk.triggered.connect(self.bulkRequested.emit)
            menu.exec(self.table.viewport().mapToGlobal(pos))
            return

        first = selected[0] if selected else row
        login = str(first.get("login") or "")
        account_id = str(first.get("account_id") or "")

        menu = QMenu(self)

        stats = menu.addAction(icon("chart", MUTED), "Статистика канала…")
        stats.setEnabled(len(selected) == 1)
        stats.setToolTip("Баллы, начисления, прогнозы и ставки за период")
        stats.triggered.connect(lambda: self.statsRequested.emit(account_id, login))

        menu.addSeparator()

        claim = menu.addAction(icon("bolt", MUTED), "Проверить бонус сейчас")
        claim.setEnabled(len(selected) == 1 and bool(first.get("enabled", True)))
        claim.setToolTip(
            "Сразу проверить этот канал и забрать сундук, если он есть. "
            "Обычно бонусы собираются автоматически."
        )
        claim.triggered.connect(lambda: self.claimRequested.emit(account_id, login))

        refresh = menu.addAction(icon("refresh", MUTED), "Обновить канал")
        refresh.setEnabled(len(selected) == 1)
        refresh.triggered.connect(lambda: self.refreshRequested.emit(account_id, login))

        menu.addSeparator()
        edit = menu.addAction(icon("edit", MUTED), "Редактировать…")
        edit.setEnabled(len(selected) == 1 and not self._running)
        edit.triggered.connect(lambda: self.editRequested.emit(account_id, login))

        priority_menu = menu.addMenu("Приоритет просмотра")
        current = int(first.get("priority") or 0)
        for value, label in (
            (0, "Обычный"),
            (1, "1 ★ — низкий"),
            (2, "2 ★"),
            (3, "3 ★"),
            (4, "4 ★"),
            (5, "5 ★ — максимальный"),
        ):
            action = priority_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(current == value)
            action.triggered.connect(
                lambda _checked=False, value=value: self.priorityChangeRequested.emit(
                    [
                        (str(row.get("account_id")), str(row.get("login")))
                        for row in selected
                    ],
                    value,
                )
            )

        targets = [
            (str(item.get("account_id")), str(item.get("login"))) for item in selected
        ]
        actions_menu = menu.addMenu(icon("flag", MUTED), "Действия канала")
        for action in ACTIVE_ACTIONS:
            visual = ACTION_VISUALS[action]
            action_item = actions_menu.addAction(
                icon(visual["icon"], visual["accent"]), ACTION_TITLES[action]
            )
            action_item.setCheckable(True)
            all_on = bool(selected) and all(
                bool(item.get(f"{action}_enabled", True)) for item in selected
            )
            action_item.setChecked(all_on)
            action_item.setEnabled(not self._running)
            action_item.setToolTip(
                "Переопределить действие для выбранных каналов"
                if not all_on
                else "Снять принудительное включение (выключить для выбранных каналов)"
            )
            action_item.triggered.connect(
                lambda _checked=False, name=action, value=not all_on: self.actionsChangeRequested.emit(
                    targets, name, value
                )
            )
        actions_menu.addSeparator()
        reset_actions = actions_menu.addAction("Как у аккаунта (сбросить)")
        reset_actions.setEnabled(not self._running)
        reset_actions.triggered.connect(
            lambda: self.actionsResetRequested.emit(targets)
        )

        copy = menu.addAction(icon("copy", MUTED), "Копировать логин")
        copy.setEnabled(len(selected) == 1)
        copy.triggered.connect(lambda: self._copy_login(login))

        open_action = menu.addAction(icon("play", MUTED), "Открыть на Twitch")
        open_action.setEnabled(len(selected) == 1)
        open_action.triggered.connect(lambda: self.openRequested.emit(login))

        menu.addSeparator()
        delete = menu.addAction(icon("trash", RED), "Удалить…")
        delete.setEnabled(not self._running)
        delete.triggered.connect(lambda: self.deleteRequested.emit(account_id, login))

        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _copy_login(self, login: str) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(login)


__all__ = ["ChannelTableView"]
