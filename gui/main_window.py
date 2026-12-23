"""Главное окно T-Miner."""

from __future__ import annotations

import logging
import queue
import shutil
import time
from collections import deque
from typing import Any

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSplitter,
    QSizePolicy,
    QStatusBar,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from miner import __version__, paths
from miner.config_store import ConfigError, save_config
from miner.engine import MinerEngine
from miner.logging_setup import setup_logging
from miner.models import (
    ACTIVE_ACTIONS,
    ACTION_TITLES,
    AccountConfig,
    AppConfig,
    ChannelConfig,
    ValidationError,
    display_proxy,
)

from . import i18n
from .dialogs import (
    AccountDialog,
    BulkChannelsDialog,
    ChannelDialog,
    ChannelStatsDialog,
    SettingsDialog,
    TokenCheckThread,
)
from .icons import app_icon, icon, logo_pixmap
from .log_panel import LogPanel
from .mentions import MentionsDialog
from .sidebar import Sidebar
from .table_view import ChannelTableView
from .theme import AMBER, DIM, GREEN, MUTED, PURPLE, PURPLE_LIGHT, RED, TEXT, BLUE
from .widgets import (
    ComboBox,
    LanguageSwitch,
    StatCard,
    StatusPill,
    icon_button,
    make_button,
)

log = logging.getLogger("miner.ui")


class MainWindow(QMainWindow):
    def __init__(self, config: AppConfig, events: queue.Queue) -> None:
        super().__init__()
        self.config = config
        self.settings = config.settings
        self._events = events
        self._qsettings = QSettings("TMiner", "TMiner")
        self._engine: MinerEngine | None = None
        self._account_statuses: dict[str, dict[str, Any]] = {}
        self._channel_states: dict[tuple[str, str], dict[str, Any]] = {}
        self._stats: dict[str, Any] = {}
        self._current_account_id: str | None = None
        self._check_threads: list[TokenCheckThread] = []
        self._quitting = False
        self._tray_hint_shown = False
        self._log_buffers: dict[str, deque[tuple[str, str, float]]] = {
            "": deque(maxlen=max(100, self.settings.keep_logs))
        }
        self._mentions: deque[dict[str, Any]] = deque(maxlen=500)
        self._unread_mentions = 0
        self._mentions_dialog: MentionsDialog | None = None
        self.tray_menu: QMenu | None = None

        self.setWindowTitle("T-Miner")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(1120, 720)
        self.resize(1380, 880)

        self._build_ui()
        self._restore_state()
        self._setup_tray()
        self._refresh_sidebar()

        initial = str(self._qsettings.value("window/current_account", "") or "")
        if initial and self.config.find_account(initial):
            self._select_account(initial)
        elif self.config.accounts:
            self._select_account(self.config.accounts[0].id)
        else:
            self._select_account("")
        self._set_running_ui(False)
        self._update_cards()

        self._timer = QTimer(self)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._process_events)
        self._timer.start()

        if self.settings.autostart_mining and self._has_runnable_account():
            QTimer.singleShot(500, self._start_engine)

    # ------------------------------------------------------------------
    # Построение интерфейса
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("Root")
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.sidebar = Sidebar()
        self.sidebar.accountSelected.connect(self._select_account)
        self.sidebar.addRequested.connect(self._add_account)
        self.sidebar.editRequested.connect(self._edit_account)
        self.sidebar.deleteRequested.connect(self._delete_account)
        self.sidebar.checkRequested.connect(self._check_account_token)
        self.sidebar.actionsResetRequested.connect(self._reset_account_actions)
        body.addWidget(self.sidebar)
        body.addWidget(self._build_content(), 1)
        root.addLayout(body, 1)
        self.setCentralWidget(central)

        status = QStatusBar()
        status.setSizeGripEnabled(False)
        status.setFixedHeight(28)
        self.status_label = QLabel("Готово")
        self.status_label.setObjectName("Dim")
        status.addWidget(self.status_label)
        self.uptime_label = QLabel("—")
        self.uptime_label.setObjectName("Dim")
        status.addPermanentWidget(self.uptime_label)
        saved = QLabel("Автосохранение включено")
        saved.setObjectName("Dim")
        status.addPermanentWidget(saved)
        self.setStatusBar(status)

    def _build_header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("Header")
        header.setFixedHeight(68)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(18, 10, 18, 10)
        layout.setSpacing(12)

        self.language_switch = LanguageSwitch()
        self.language_switch.set_language(self.settings.ui_language)
        self.language_switch.languageChanged.connect(self._set_ui_language)
        layout.addWidget(self.language_switch, 0, Qt.AlignmentFlag.AlignVCenter)

        logo = QLabel()
        logo.setPixmap(logo_pixmap(38))
        layout.addWidget(logo)

        titles = QVBoxLayout()
        titles.setSpacing(0)
        title = QLabel("T-Miner")
        title.setObjectName("AppTitle")
        subtitle = QLabel("Бонусы · прогнозы · рейды · дропсы · просмотр — под контролем")
        subtitle.setObjectName("AppSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        layout.addLayout(titles)
        layout.addStretch(1)

        self.mentions_button = make_button(
            "Упоминания",
            icon_name="bell",
            variant="ghost",
            tooltip="Кто, когда и где упомянул вас в чате",
        )
        self.mentions_button.setFixedHeight(36)
        self.mentions_button.clicked.connect(self._show_mentions)
        layout.addWidget(self.mentions_button)

        self.status_pill = StatusPill()
        layout.addWidget(self.status_pill)

        self.start_button = make_button("Запустить", icon_name="play", variant="primary")
        self.start_button.setFixedWidth(142)
        self.start_button.setFixedHeight(36)
        self.start_button.clicked.connect(self._toggle_engine)
        layout.addWidget(self.start_button)

        settings_button = icon_button("settings", "Настройки", color=MUTED)
        settings_button.clicked.connect(self._open_settings)
        layout.addWidget(settings_button)
        return header

    def _build_content(self) -> QWidget:
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 16, 20, 10)
        layout.setSpacing(14)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.card_balance = StatCard(
            "Баланс", "—", "по выбранному аккаунту", accent=PURPLE_LIGHT, icon_name="gem"
        )
        self.card_bonus = StatCard(
            "Бонусы", "0", "за текущий запуск", accent=GREEN, icon_name="bolt"
        )
        self.card_watch = StatCard(
            "Просмотр", "0 мин", "0 сессий", accent=BLUE, icon_name="play"
        )
        self.card_raids = StatCard(
            "Рейды", "0", "0 баллов за рейды", accent="#FF8A65", icon_name="flag"
        )
        self.card_channels = StatCard(
            "Каналы", "0 / 0", "в эфире", accent=TEXT, icon_name="refresh"
        )
        for card in (
            self.card_balance,
            self.card_bonus,
            self.card_watch,
            self.card_raids,
            self.card_channels,
        ):
            cards.addWidget(card, 1)
        layout.addLayout(cards)

        header_row = QHBoxLayout()
        header_row.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.account_title = QLabel("Аккаунты")
        self.account_title.setObjectName("SectionTitle")
        self.account_subtitle = QLabel("Добавьте аккаунт, чтобы начать")
        self.account_subtitle.setObjectName("Muted")
        titles.addWidget(self.account_title)
        titles.addWidget(self.account_subtitle)
        header_row.addLayout(titles, 1)

        self.bulk_button = make_button("Списком", icon_name="plus", variant="ghost")
        self.bulk_button.clicked.connect(self._bulk_channels)
        header_row.addWidget(self.bulk_button)

        self.add_channel_button = make_button("Канал", icon_name="plus", variant="primary")
        self.add_channel_button.clicked.connect(self._add_channel)
        header_row.addWidget(self.add_channel_button)
        layout.addLayout(header_row)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Поиск канала…")
        self.search_edit.setMinimumWidth(170)
        self.search_edit.setMaximumWidth(320)
        self.search_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.addAction(icon("search", DIM), QLineEdit.ActionPosition.LeadingPosition)
        self.search_edit.textChanged.connect(lambda text: self.table_view.set_search(text))

        self.sort_combo = ComboBox()
        self.sort_combo.setFixedWidth(176)
        self.sort_combo.setToolTip("Сортировка списка стримеров")
        for label, value in (
            ("Сначала в эфире", (2, Qt.SortOrder.AscendingOrder)),
            ("По приоритету", (1, Qt.SortOrder.AscendingOrder)),
            ("По имени", (0, Qt.SortOrder.AscendingOrder)),
            ("По баллам", (3, Qt.SortOrder.DescendingOrder)),
            ("По просмотру", (4, Qt.SortOrder.AscendingOrder)),
        ):
            self.sort_combo.addItem(label, value)
        self.sort_combo.currentIndexChanged.connect(
            lambda: self.table_view.set_sort(*self.sort_combo.currentData())
        )

        self.refresh_button = icon_button("refresh", "Обновить статусы и балансы")
        self.refresh_button.clicked.connect(self._refresh_all)

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)

        table_card = QFrame()
        table_card.setObjectName("Card")
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(10, 8, 10, 6)
        table_layout.setSpacing(6)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(self.sort_combo)
        controls.addWidget(self.search_edit)
        controls.addStretch(1)
        controls.addWidget(self.refresh_button)
        table_layout.addLayout(controls)
        self.table_view = ChannelTableView()
        self.table_view.addRequested.connect(self._add_channel)
        self.table_view.bulkRequested.connect(self._bulk_channels)
        self.table_view.editRequested.connect(self._edit_channel)
        self.table_view.deleteRequested.connect(self._delete_channel)
        self.table_view.claimRequested.connect(self._claim_channel)
        self.table_view.statsRequested.connect(self._show_channel_stats)
        self.table_view.refreshRequested.connect(self._refresh_channel)
        self.table_view.priorityChangeRequested.connect(self._apply_priority_bulk)
        self.table_view.actionsChangeRequested.connect(self._apply_channel_actions)
        self.table_view.actionsResetRequested.connect(self._reset_channel_actions)
        self.table_view.openRequested.connect(self._open_twitch)
        self.table_view.emptyAddRequested.connect(self._empty_add)
        table_layout.addWidget(self.table_view)
        self.splitter.addWidget(table_card)

        self.log_panel = LogPanel()
        self.log_panel.set_limits(max_entries=self.settings.keep_logs, level=self.settings.log_level)
        self.log_panel.accountFilterChanged.connect(lambda _key: self._render_logs())
        self.log_panel.clearRequested.connect(self._clear_logs)
        self.splitter.addWidget(self.log_panel)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setSizes([540, 200])
        layout.addWidget(self.splitter, 1)

        shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        shortcut.activated.connect(lambda: self.search_edit.setFocus())
        return content

    # ------------------------------------------------------------------
    # Состояние окна и аккаунты
    # ------------------------------------------------------------------

    def _restore_state(self) -> None:
        geometry = self._qsettings.value("window/geometry")
        if geometry:
            self.restoreGeometry(geometry)
        splitter = self._qsettings.value("window/splitter")
        if splitter:
            self.splitter.restoreState(splitter)

    def _save_state(self) -> None:
        self._qsettings.setValue("window/geometry", self.saveGeometry())
        self._qsettings.setValue("window/splitter", self.splitter.saveState())
        self._qsettings.setValue("window/current_account", self._current_account_id or "")

    def _setup_tray(self) -> None:
        self.tray: QSystemTrayIcon | None = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(app_icon(), self)
        tray.setToolTip("T-Miner")
        menu = QMenu(self)
        self.tray_menu = menu
        show_action = menu.addAction(icon("gem", PURPLE), "Показать окно")
        show_action.triggered.connect(self._show_from_tray)
        menu.addSeparator()
        self.tray_start_action = menu.addAction(icon("play", GREEN), "Запустить майнер")
        self.tray_start_action.triggered.connect(self._start_engine)
        self.tray_stop_action = menu.addAction(icon("stop", RED), "Остановить майнер")
        self.tray_stop_action.triggered.connect(self._stop_engine)
        menu.addSeparator()
        quit_action = menu.addAction(icon("x", MUTED), "Выход")
        quit_action.triggered.connect(self._quit_from_tray)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self.tray = tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._show_from_tray()

    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_from_tray(self) -> None:
        self._quitting = True
        self.close()

    def _has_runnable_account(self) -> bool:
        return any(
            account.enabled
            and account.token
            and any(channel.enabled for channel in account.channels)
            for account in self.config.accounts
        )

    def _selected_account(self) -> AccountConfig | None:
        if not self._current_account_id:
            return None
        return self.config.find_account(self._current_account_id)

    def _account_balances(self) -> dict[str, int]:
        balances: dict[str, int] = {}
        for (account_id, _login), state in self._channel_states.items():
            balance = state.get("balance")
            if isinstance(balance, int):
                balances[account_id] = balances.get(account_id, 0) + balance
        return balances

    def _active_channels(self) -> dict[str, list[str]]:
        """Каналы, которые сейчас смотрятся (занимают слот просмотра), по аккаунтам."""
        active: dict[str, list[str]] = {}
        for (account_id, login), state in self._channel_states.items():
            if state.get("watching"):
                active.setdefault(account_id, []).append(login)
        for logins in active.values():
            logins.sort()
        return active

    def _refresh_sidebar(self) -> None:
        self.sidebar.refresh(
            self.config.accounts,
            self._account_statuses,
            self._stats.get("accounts", {}) if isinstance(self._stats, dict) else {},
            self._account_balances(),
            self._current_account_id,
            active=self._active_channels(),
            show_avatars=self.settings.show_avatars,
        )
        self.log_panel.set_accounts(
            [(account.id, account.name) for account in self.config.accounts],
            self._current_account_id or "",
        )
        if self._engine is not None:
            self.sidebar.set_running(self._engine.is_running)

    def _select_account(self, account_id: str) -> None:
        if getattr(self, "_in_select", False):
            return
        self._in_select = True
        try:
            self._current_account_id = account_id or None
            account = self.config.find_account(account_id) if account_id else None
            self.table_view.set_account(account, self._channel_states, self.settings)

            if account is None:
                self.account_title.setProperty("tms_no_translate", False)
                self.account_title.setText("Аккаунты")
                self.account_subtitle.setText("Добавьте аккаунт, чтобы начать")
                self.account_subtitle.setStyleSheet("")
            else:
                status = self._account_statuses.get(account.id, {})
                user = status.get("user") or {}
                login = user.get("login") if isinstance(user, dict) else None
                parts: list[str] = []
                if login:
                    parts.append(f"@{login}")
                channel_count = len(account.channels)
                parts.append(f"{channel_count} {self._channels_word(channel_count)}")
                parts.append("вход по коду" if account.auth_type == "tv" else "токен из браузера")
                self.account_title.setProperty("tms_no_translate", True)
                self.account_title.setText(account.name)
                self.account_subtitle.setText("  ·  ".join(parts))
                tip = "  ·  ".join(parts)
                if account.proxy:
                    tip += f"\nПрокси аккаунта: {display_proxy(account.proxy)}"
                self.account_subtitle.setToolTip(tip)
                if status.get("status") == "auth_error":
                    self.account_subtitle.setStyleSheet(f"color: {RED};")
                else:
                    self.account_subtitle.setStyleSheet("")

            running = self._engine is not None and self._engine.is_running
            self.add_channel_button.setEnabled(account is not None and not running)
            self.bulk_button.setEnabled(account is not None and not running)
            self._update_cards()

            item = self.sidebar.list.currentItem()
            current = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
            if (current or "") != (account_id or ""):
                self.sidebar.select(account_id)
            self._qsettings.setValue("window/current_account", account_id or "")
            self.log_panel.follow_account(account_id or "")
            self._render_logs()
        finally:
            self._in_select = False

    def _update_cards(self) -> None:
        account = self._selected_account()
        states = [
            state
            for (account_id, _login), state in self._channel_states.items()
            if account is not None and account_id == account.id
        ]
        balance = sum(
            int(state["balance"])
            for state in states
            if isinstance(state.get("balance"), int)
        )
        with_balance = sum(1 for state in states if isinstance(state.get("balance"), int))
        live = sum(1 for state in states if state.get("live"))
        total = len(account.channels) if account else 0
        stats = self._stats.get("accounts", {}).get(account.id, {}) if account and isinstance(self._stats, dict) else {}
        claims = int(stats.get("claims") or 0)
        points = int(stats.get("points_claimed") or 0)
        watch_minutes = int(stats.get("watch_minutes") or 0)
        sessions = int(stats.get("watch_sessions") or 0)
        raids = int(stats.get("raids") or 0)
        raid_points = int(stats.get("raid_points") or 0)

        self.card_balance.set_value(
            self._format_number(balance) if account else "—",
            f"{with_balance} с баллами" if account else "нет аккаунта",
        )
        self.card_bonus.set_value(
            str(claims) if account else "0",
            f"{self._format_number(points)} очков" if account else "за текущий запуск",
        )
        self.card_watch.set_value(
            f"{self._format_number(watch_minutes)} мин" if account else "0 мин",
            f"{sessions} сессий" if account else "0 сессий",
        )
        self.card_raids.set_value(
            str(raids) if account else "0",
            f"{self._format_number(raid_points)} баллов за рейды"
            if account
            else "0 баллов за рейды",
        )
        self.card_channels.set_value(
            f"{live} / {total}" if account else "0 / 0",
            "в эфире" if account else "в эфире",
        )

        uptime = float(self._stats.get("uptime") or 0.0) if isinstance(self._stats, dict) else 0.0
        if self._engine is not None and self._engine.is_running:
            self.uptime_label.setText(f"В работе: {self._format_duration(uptime)}")
        else:
            self.uptime_label.setText("—")

    # ------------------------------------------------------------------
    # Аккаунты
    # ------------------------------------------------------------------

    def _add_account(self) -> None:
        if self._engine is not None and self._engine.is_running:
            self._warn_running()
            return
        dialog = AccountDialog(self, settings=self.settings)
        if dialog.exec() != AccountDialog.DialogCode.Accepted:
            return
        account = dialog.result_account
        self.config.accounts.append(account)
        self._account_statuses.setdefault(account.id, {"status": "offline"})
        self._save_config()
        self._current_account_id = account.id
        self._refresh_sidebar()
        self._select_account(account.id)
        log.info("Добавлен аккаунт «%s» (%d каналов)", account.name, len(account.channels))
        self.status_label.setText(f"Аккаунт «{account.name}» добавлен")

    def _edit_account(self, account_id: str) -> None:
        if self._engine is not None and self._engine.is_running:
            self._warn_running()
            return
        account = self.config.find_account(account_id)
        if account is None:
            return
        dialog = AccountDialog(self, account=account, settings=self.settings)
        if dialog.exec() != AccountDialog.DialogCode.Accepted:
            return
        updated = dialog.result_account
        token_changed = updated.token != account.token
        auth_changed = updated.auth_type != account.auth_type
        account.name = updated.name
        account.token = updated.token
        account.proxy = updated.proxy
        account.enabled = updated.enabled
        account.auth_type = updated.auth_type
        account.claim = updated.claim
        account.watch = updated.watch
        account.predictions = updated.predictions
        account.raids = updated.raids
        account.drops = updated.drops
        account.avatar_url = updated.avatar_url
        if token_changed or auth_changed:
            self._account_statuses[account.id] = {"status": "offline"}
        self._save_config()
        self._refresh_sidebar()
        if self._current_account_id == account.id:
            self._select_account(account.id)
        self.status_label.setText(f"Аккаунт «{account.name}» сохранён")

    def _delete_account(self, account_id: str) -> None:
        if self._engine is not None and self._engine.is_running:
            self._warn_running()
            return
        account = self.config.find_account(account_id)
        if account is None:
            return
        answer = QMessageBox.question(
            self,
            "Удалить аккаунт",
            f"Удалить аккаунт «{account.name}» и {len(account.channels)} "
            f"{self._channels_word(len(account.channels))}?\n\nOAuth-токен и настройки каналов будут удалены.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.config.accounts.remove(account)
        self._account_statuses.pop(account.id, None)
        for key in [key for key in self._channel_states if key[0] == account.id]:
            self._channel_states.pop(key, None)
        try:
            shutil.rmtree(paths.states_dir() / account.id, ignore_errors=True)
        except OSError:
            pass
        self._save_config()
        next_id = self.config.accounts[0].id if self.config.accounts else ""
        self._current_account_id = next_id or None
        self._refresh_sidebar()
        self._select_account(next_id)
        log.info("Удалён аккаунт «%s»", account.name)

    def _check_account_token(self, account_id: str) -> None:
        account = self.config.find_account(account_id)
        if account is None:
            return
        if not account.token:
            QMessageBox.warning(self, "Нет токена", "У этого аккаунта не указан OAuth-токен.")
            return
        self.status_label.setText(f"Проверяю токен «{account.name}»…")
        thread = TokenCheckThread(
            account.token,
            account.proxy,
            account.effective_client_id(self.settings.client_id),
            self.settings.language,
        )
        self._check_threads.append(thread)

        def on_ok(user: dict) -> None:
            account.avatar_url = str(user.get("avatar_url") or account.avatar_url)
            self._account_statuses[account.id] = {
                "status": "offline",
                "message": "Токен действителен",
                "user": user,
            }
            self._refresh_sidebar()
            if self._current_account_id == account.id:
                self._select_account(account.id)
            login = user.get("login") or ""
            self.status_label.setText("Токен действителен")
            mode_text = (
                "Баланс, просмотр, бонусы, прогнозы, рейды и дропсы."
                if account.auth_type == "tv"
                else "Работают баланс, просмотр и пассивные баллы. "
                "Бонусы, прогнозы, рейды и дропсы — только после входа по коду."
            )
            QMessageBox.information(
                self,
                "Токен действителен",
                f"Аккаунт: <b>{user.get('display_name') or login}</b> (@{login}).<br>"
                f"{mode_text}<br><br>Можно запускать майнер.",
            )

        def on_failed(message: str) -> None:
            self.status_label.setText("Токен отклонён")
            QMessageBox.warning(
                self,
                "Токен не прошёл проверку",
                f"{message}\n\nСкопируйте свежий cookie auth-token с twitch.tv и обновите аккаунт.",
            )

        def on_finished() -> None:
            if thread in self._check_threads:
                self._check_threads.remove(thread)

        thread.ok.connect(on_ok)
        thread.failed.connect(on_failed)
        thread.finished.connect(on_finished)
        thread.start()

    # ------------------------------------------------------------------
    # Каналы
    # ------------------------------------------------------------------

    def _add_channel(self) -> None:
        if self._engine is not None and self._engine.is_running:
            self._warn_running()
            return
        account = self._selected_account()
        if account is None:
            self._add_account()
            return
        dialog = ChannelDialog(
            self,
            existing={channel.login for channel in account.channels},
            settings=self.settings,
            account=account,
        )
        if dialog.exec() != ChannelDialog.DialogCode.Accepted:
            return
        channel = dialog.result_channel
        account.channels.append(channel)
        self._channel_states[(account.id, channel.login)] = {}
        self._save_config()
        self.table_view.set_account(account, self._channel_states, self.settings)
        self._refresh_sidebar()
        self._select_account(account.id)
        self.status_label.setText(f"Канал @{channel.login} добавлен")

    def _bulk_channels(self) -> None:
        if self._engine is not None and self._engine.is_running:
            self._warn_running()
            return
        account = self._selected_account()
        if account is None:
            self._add_account()
            return
        dialog = BulkChannelsDialog(
            self, settings=self.settings, account=account
        )
        if dialog.exec() != BulkChannelsDialog.DialogCode.Accepted:
            return
        existing = {channel.login for channel in account.channels}
        added = 0
        for channel in dialog.result_channels:
            if channel.login in existing:
                continue
            account.channels.append(channel)
            self._channel_states[(account.id, channel.login)] = {}
            existing.add(channel.login)
            added += 1
        if not added:
            self.status_label.setText("Новых каналов нет — все уже добавлены")
            return
        self._save_config()
        self.table_view.set_account(account, self._channel_states, self.settings)
        self._refresh_sidebar()
        self._select_account(account.id)
        log.info("В аккаунт «%s» добавлено каналов: %d", account.name, added)
        self.status_label.setText(f"Добавлено каналов: {added}")

    def _empty_add(self) -> None:
        if not self.config.accounts:
            self._add_account()
        else:
            self._add_channel()

    def _edit_channel(self, account_id: str, login: str) -> None:
        if self._engine is not None and self._engine.is_running:
            self._warn_running()
            return
        account = self.config.find_account(account_id)
        channel = account.find_channel(login) if account else None
        if account is None or channel is None:
            return
        dialog = ChannelDialog(
            self,
            channel=channel,
            settings=self.settings,
            account=account,
        )
        if dialog.exec() != ChannelDialog.DialogCode.Accepted:
            return
        updated = dialog.result_channel
        channel.enabled = updated.enabled
        channel.claim = updated.claim
        channel.watch = updated.watch
        channel.predictions = updated.predictions
        channel.raids = updated.raids
        channel.note = updated.note
        channel.priority = updated.priority
        self._save_config()
        self.table_view.set_account(account, self._channel_states, self.settings)
        self._refresh_sidebar()
        self._select_account(account.id)
        self.status_label.setText(f"Канал @{login} сохранён")

    def _delete_channel(self, account_id: str, login: str) -> None:
        if self._engine is not None and self._engine.is_running:
            self._warn_running()
            return
        account = self.config.find_account(account_id)
        channel = account.find_channel(login) if account else None
        if account is None or channel is None:
            return
        answer = QMessageBox.question(
            self,
            "Удалить канал",
            f"Удалить канал @{login} из аккаунта «{account.name}»?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        account.channels.remove(channel)
        self._channel_states.pop((account.id, login), None)
        self._save_config()
        self.table_view.set_account(account, self._channel_states, self.settings)
        self._refresh_sidebar()
        self._select_account(account.id)
        self.status_label.setText(f"Канал @{login} удалён")

    def _apply_priority_bulk(self, rows: list, priority: int) -> None:
        value = max(0, min(5, int(priority)))
        running = self._engine is not None and self._engine.is_running
        changed = 0
        for account_id, login in rows:
            account = self.config.find_account(str(account_id))
            channel = account.find_channel(str(login)) if account else None
            if account is None or channel is None:
                continue
            channel.priority = value
            changed += 1
            if running:
                self._engine.send_command(
                    "set_priority",
                    {
                        "account_id": account.id,
                        "login": channel.login,
                        "priority": value,
                    },
                )
        if not changed:
            return
        self._save_config()
        account = self._selected_account()
        if account is not None:
            self.table_view.set_account(account, self._channel_states, self.settings)
        label = "обычный" if value == 0 else f"{value} ★ ({value} из 5)"
        self.status_label.setText(f"Приоритет {label} — каналов: {changed}")

    def _apply_channel_actions(self, rows: list, action: str, value: bool) -> None:
        if action not in ACTIVE_ACTIONS:
            return
        if self._engine is not None and self._engine.is_running:
            self._warn_running()
            return
        changed = 0
        for account_id, login in rows:
            account = self.config.find_account(str(account_id))
            channel = account.find_channel(str(login)) if account else None
            if account is None or channel is None:
                continue
            setattr(channel, action, bool(value))
            changed += 1
        if not changed:
            return
        self._save_config()
        account = self._selected_account()
        if account is not None:
            self.table_view.set_account(account, self._channel_states, self.settings)
        title = ACTION_TITLES.get(action, action)
        self.status_label.setText(
            f"{title}: {'включено' if value else 'выключено'} для каналов: {changed}"
        )

    def _reset_channel_actions(self, rows: list) -> None:
        if self._engine is not None and self._engine.is_running:
            self._warn_running()
            return
        changed = 0
        for account_id, login in rows:
            account = self.config.find_account(str(account_id))
            channel = account.find_channel(str(login)) if account else None
            if account is None or channel is None:
                continue
            for action in ACTIVE_ACTIONS:
                setattr(channel, action, None)
            changed += 1
        if not changed:
            return
        self._save_config()
        account = self._selected_account()
        if account is not None:
            self.table_view.set_account(account, self._channel_states, self.settings)
        self.status_label.setText(
            f"Действия каналов сброшены к настройкам аккаунта: {changed}"
        )

    def _reset_account_actions(self, account_id: str) -> None:
        if self._engine is not None and self._engine.is_running:
            self._warn_running()
            return
        account = self.config.find_account(account_id)
        if account is None:
            return
        for action in ACTIVE_ACTIONS:
            setattr(account, action, None)
        self._save_config()
        if self._current_account_id == account.id:
            self.table_view.set_account(account, self._channel_states, self.settings)
        self.status_label.setText(
            f"Действия аккаунта «{account.name}» снова как в общих настройках"
        )

    def _open_twitch(self, login: str) -> None:
        QDesktopServices.openUrl(QUrl(f"https://www.twitch.tv/{login}"))

    # ------------------------------------------------------------------
    # Управление движком
    # ------------------------------------------------------------------

    def _toggle_engine(self) -> None:
        if self._engine is not None and self._engine.is_running:
            self._stop_engine()
        else:
            self._start_engine()

    def _start_engine(self) -> None:
        if self._engine is not None and self._engine.is_running:
            return
        if not self._has_runnable_account():
            QMessageBox.warning(
                self,
                "Нечего запускать",
                "Добавьте аккаунт с OAuth-токеном и хотя бы одним включённым каналом.",
            )
            return
        self._save_config()
        while True:
            try:
                self._events.get_nowait()
            except queue.Empty:
                break
        self._stats = {}
        for account in self.config.accounts:
            if not account.enabled or not account.token:
                continue
            if not any(channel.enabled for channel in account.channels):
                continue
            state = self._account_statuses.setdefault(account.id, {})
            state["status"] = "starting"
            state["message"] = "Запуск…"
        log.info("Запуск майнера")
        self._engine = MinerEngine(self.config, self._events.put)
        self._engine.start()
        self.status_pill.set_status("starting")
        self.status_label.setText("Запускаю майнер…")
        self._set_running_ui(True)
        self._refresh_sidebar()
        if self.settings.start_minimized and self.tray is not None:
            self.hide()

    def _stop_engine(self) -> None:
        if self._engine is None:
            return
        log.info("Остановка майнера по команде пользователя")
        self._engine.stop()
        self.status_pill.set_status("stopping")
        self.status_label.setText("Останавливаю майнер…")
        self.start_button.setEnabled(False)

    def _set_running_ui(self, running: bool) -> None:
        self.start_button.setEnabled(True)
        if running:
            self.start_button.setText("Остановить")
            self.start_button.setIcon(icon("stop", RED))
            self.start_button.setProperty("variant", "danger")
        else:
            self.start_button.setText("Запустить")
            self.start_button.setIcon(icon("play", "#FFFFFF"))
            self.start_button.setProperty("variant", "primary")
        self.start_button.style().unpolish(self.start_button)
        self.start_button.style().polish(self.start_button)

        self.sidebar.set_running(running)
        self.table_view.set_running(running)
        account = self._selected_account()
        self.add_channel_button.setEnabled(account is not None and not running)
        self.bulk_button.setEnabled(account is not None and not running)
        if hasattr(self, "tray_start_action"):
            self.tray_start_action.setEnabled(not running)
            self.tray_stop_action.setEnabled(running)
        if not running:
            self.uptime_label.setText("—")

    def _refresh_all(self) -> None:
        if self._engine is not None and self._engine.is_running:
            account = self._selected_account()
            self._engine.send_command(
                "refresh", {"account_id": account.id if account else None}
            )
            self.status_label.setText("Обновляю статусы и балансы…")
        else:
            self.status_label.setText("Майнер не запущен")

    def _claim_channel(self, account_id: str, login: str) -> None:
        if self._engine is not None and self._engine.is_running:
            self._engine.send_command("claim", {"account_id": account_id, "login": login})
            self.status_label.setText(f"Проверяю бонус на @{login}…")
        else:
            self.status_label.setText("Сначала запустите майнер")

    def _show_channel_stats(self, account_id: str, login: str) -> None:
        account = self.config.find_account(account_id)
        channel = account.find_channel(login) if account is not None else None
        if account is None or channel is None:
            return
        running = self._engine is not None and self._engine.is_running
        stats = self._stats if isinstance(self._stats, dict) else {}
        uptime = float(stats.get("uptime") or 0.0)
        session_start = time.time() - uptime if running and uptime > 0 else None
        dialog = ChannelStatsDialog(
            account,
            channel,
            self,
            session_start=session_start,
            running=running,
        )
        dialog.exec()

    def _refresh_channel(self, account_id: str, login: str) -> None:
        if self._engine is not None and self._engine.is_running:
            self._engine.send_command(
                "refresh", {"account_id": account_id, "login": login}
            )
            self.status_label.setText(f"Обновляю @{login}…")

    # ------------------------------------------------------------------
    # События движка
    # ------------------------------------------------------------------

    def _process_events(self) -> None:
        processed = 0
        while processed < 400:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break
            try:
                self._handle_event(event)
            except Exception:  # noqa: BLE001
                log.exception("Ошибка обработки события интерфейса: %r", event)
            processed += 1

    def _handle_event(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "log":
            self._on_log_event(event)
        elif kind == "channel":
            self._on_channel_event(event)
        elif kind == "account":
            self._on_account_event(event)
        elif kind == "stats":
            self._on_stats_event(event)
        elif kind == "bonus":
            self._on_bonus_event(event)
        elif kind == "mention":
            self._on_mention_event(event)
        elif kind == "engine":
            self._on_engine_event(event)

    def _on_log_event(self, event: dict[str, Any]) -> None:
        level = str(event.get("level") or "INFO")
        message = str(event.get("message") or "")
        ts = float(event.get("ts") or time.time())
        account_id = str(event.get("account_id") or "")

        buffer = self._log_buffers.get(account_id)
        if buffer is None:
            buffer = deque(maxlen=max(100, self.settings.keep_logs))
            self._log_buffers[account_id] = buffer
        buffer.append((level, message, ts))

        current = self.log_panel.current_key()
        if current == "*" or current == account_id:
            self.log_panel.append_log(level, message, ts)

    def _render_logs(self) -> None:
        key = self.log_panel.current_key()
        keep = max(100, self.settings.keep_logs)
        if key == "*":
            entries: list[tuple[str, str, float]] = []
            for buffer in self._log_buffers.values():
                entries.extend(buffer)
            entries.sort(key=lambda item: item[2])
            entries = entries[-keep:]
            suffix = "все аккаунты"
        elif key == "":
            entries = list(self._log_buffers.get("", ()))[-keep:]
            suffix = "система"
        else:
            entries = list(self._log_buffers.get(key, ()))[-keep:]
            account = self.config.find_account(key)
            suffix = account.name if account is not None else key
        self.log_panel.show_entries(entries)
        self.log_panel.set_title(suffix)

    def _clear_logs(self, key: str) -> None:
        if key == "*":
            for buffer in self._log_buffers.values():
                buffer.clear()
        else:
            buffer = self._log_buffers.get(key)
            if buffer is not None:
                buffer.clear()
        self._render_logs()

    def _on_channel_event(self, event: dict[str, Any]) -> None:
        account_id = str(event.get("account_id") or "")
        login = str(event.get("login") or "")
        if not account_id or not login:
            return
        key = (account_id, login)
        merged = dict(self._channel_states.get(key, {}))
        merged.update(event)
        self._channel_states[key] = merged
        changed = False
        if event.get("avatar_url"):
            account = self.config.find_account(account_id)
            channel = account.find_channel(login) if account is not None else None
            if channel is not None:
                avatar_url = str(event.get("avatar_url") or "")
                if avatar_url and channel.avatar_url != avatar_url:
                    channel.avatar_url = avatar_url
                    changed = True
        self.table_view.update_channel(merged)
        if changed:
            self._save_config(show_error=False)
        self._update_cards()
        self._schedule_sidebar_refresh()

    def _on_account_event(self, event: dict[str, Any]) -> None:
        account_id = str(event.get("account_id") or "")
        if not account_id:
            return
        state = dict(self._account_statuses.get(account_id, {}))
        new_status = str(event.get("status") or "")
        if new_status in ("offline", "auth_error", "error", "running", "online", "starting"):
            state["status"] = new_status
        if event.get("message"):
            state["message"] = str(event["message"])
        avatar_changed = False
        if isinstance(event.get("user"), dict) and event["user"]:
            state["user"] = dict(event["user"])
            avatar_url = str(event["user"].get("avatar_url") or "")
            if avatar_url:
                account = self.config.find_account(account_id)
                if account is not None and account.avatar_url != avatar_url:
                    account.avatar_url = avatar_url
                    avatar_changed = True
        self._account_statuses[account_id] = state
        if avatar_changed:
            self._save_config(show_error=False)
        if account_id == self._current_account_id:
            self._select_account(account_id)
        self._schedule_sidebar_refresh()

    def _on_stats_event(self, event: dict[str, Any]) -> None:
        self._stats = event
        accounts = event.get("accounts") or {}
        if isinstance(accounts, dict):
            for account_id, info in accounts.items():
                if not isinstance(info, dict):
                    continue
                state = self._account_statuses.setdefault(str(account_id), {})
                status = info.get("status")
                if status in ("offline", "auth_error", "error", "running", "online", "starting"):
                    state["status"] = status
                if info.get("message"):
                    state["message"] = info["message"]
        self._update_cards()
        self._schedule_sidebar_refresh()

    def _on_bonus_event(self, event: dict[str, Any]) -> None:
        points = int(event.get("points") or 0)
        login = str(event.get("login") or "")
        display = str(event.get("display_name") or login)
        balance = event.get("balance")
        text = f"+{points} очков на {display} (@{login})"
        if balance is not None:
            text += f", баланс {balance}"
        self.status_label.setText("Бонус получен: " + text)
        if self.settings.notify_on_claim and self.tray is not None:
            self.tray.showMessage(
                "Бонусный сундук получен",
                text,
                QSystemTrayIcon.MessageIcon.Information,
                6000,
            )

    def _on_mention_event(self, event: dict[str, Any]) -> None:
        account_id = str(event.get("account_id") or "")
        account = self.config.find_account(account_id)
        item = dict(event)
        item["account_name"] = account.name if account is not None else account_id
        self._mentions.append(item)
        if self._mentions_dialog is not None and self._mentions_dialog.isVisible():
            self._mentions_dialog.add_mention(item)
            self._unread_mentions = 0
        else:
            self._unread_mentions += 1
        self._update_mentions_button()

        channel = str(event.get("channel") or "")
        user = str(event.get("display_name") or event.get("login") or "")
        message = str(event.get("message") or "")
        self.status_label.setText(f"Упоминание от @{user} в #{channel}: {message[:90]}")
        if self.tray is not None:
            self.tray.showMessage(
                f"Упоминание в чате · #{channel}",
                f"@{user}: {message[:180]}",
                QSystemTrayIcon.MessageIcon.Information,
                7000,
            )

    def _update_mentions_button(self) -> None:
        unread = bool(self._unread_mentions)
        self.mentions_button.setText(
            f"Упоминания · {self._unread_mentions}" if unread else "Упоминания"
        )
        self.mentions_button.setProperty("attention", unread)
        self.mentions_button.style().unpolish(self.mentions_button)
        self.mentions_button.style().polish(self.mentions_button)

    def _show_mentions(self) -> None:
        if self._mentions_dialog is None:
            self._mentions_dialog = MentionsDialog(self)
            self._mentions_dialog.openRequested.connect(self._open_twitch)
            self._mentions_dialog.clearRequested.connect(self._clear_mentions)
        self._mentions_dialog.set_mentions(self._mentions)
        self._mentions_dialog.show()
        self._mentions_dialog.raise_()
        self._mentions_dialog.activateWindow()
        self._unread_mentions = 0
        self._update_mentions_button()

    def _clear_mentions(self) -> None:
        self._mentions.clear()
        if self._mentions_dialog is not None:
            self._mentions_dialog.clear_mentions()
        self._unread_mentions = 0
        self._update_mentions_button()

    def _on_engine_event(self, event: dict[str, Any]) -> None:
        state = str(event.get("state") or "")
        message = str(event.get("message") or "")
        if state == "starting":
            self.status_pill.set_status("starting")
            self.status_label.setText("Запускаю майнер…")
        elif state == "running":
            self.status_pill.set_status("running")
            self.status_label.setText("Майнер работает")
            self._set_running_ui(True)
        elif state == "stopping":
            self.status_pill.set_status("stopping")
            self.status_label.setText("Останавливаю майнер…")
            self.start_button.setEnabled(False)
        elif state == "error":
            self.status_pill.set_status("error")
            self.status_label.setText("Ошибка запуска")
            if not self._quitting:
                QMessageBox.critical(
                    self,
                    "Майнер остановлен",
                    message or "Не удалось запустить майнер. Подробности в журнале.",
                )
        elif state == "stopped":
            self.status_pill.set_status("idle")
            self.status_label.setText("Остановлен")
            self._engine = None
            self._set_running_ui(False)
            self._refresh_sidebar()
            self._update_cards()
        self._schedule_sidebar_refresh()

    def _schedule_sidebar_refresh(self) -> None:
        if getattr(self, "_sidebar_scheduled", False):
            return
        self._sidebar_scheduled = True
        QTimer.singleShot(350, self._flush_sidebar_refresh)

    def _flush_sidebar_refresh(self) -> None:
        self._sidebar_scheduled = False
        self._refresh_sidebar()
        self._update_cards()

    # ------------------------------------------------------------------
    # Настройки и сервисные действия
    # ------------------------------------------------------------------

    def _set_ui_language(self, language: str) -> None:
        language = "en" if language == "en" else "ru"
        self.language_switch.set_language(language)
        if language == self.settings.ui_language:
            return
        self.settings.ui_language = language
        self.config.settings = self.settings
        i18n.set_language(language)
        self._save_config(show_error=False)
        self._refresh_sidebar()
        self._select_account(self._current_account_id or "")
        self._update_cards()
        self._render_logs()
        model = self.table_view.model
        if model.columnCount():
            model.headerDataChanged.emit(
                Qt.Orientation.Horizontal, 0, model.columnCount() - 1
            )
        self.table_view.table.viewport().update()
        if self.tray_menu is not None:
            i18n.retranslate_menu(self.tray_menu)

    def _open_settings(self) -> None:
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec() != SettingsDialog.DialogCode.Accepted:
            return
        self.settings = dialog.result_settings
        self.config.settings = self.settings
        setup_logging(self._events.put, self.settings.log_level)
        self.log_panel.set_limits(
            max_entries=self.settings.keep_logs,
            level=self.settings.log_level,
        )
        for key, buffer in list(self._log_buffers.items()):
            self._log_buffers[key] = deque(buffer, maxlen=max(100, self.settings.keep_logs))
        self._render_logs()
        self._refresh_sidebar()
        account = self._selected_account()
        if account is not None:
            self.table_view.set_account(account, self._channel_states, self.settings)
        self._save_config()
        level = "применятся после перезапуска майнера"
        if self._engine is not None and self._engine.is_running:
            self.status_label.setText(f"Настройки сохранены и {level}")
            log.info("Настройки сохранены; изменения применятся после перезапуска")
        else:
            self.status_label.setText("Настройки сохранены")
            log.info("Настройки сохранены")

    def _save_config(self, *, show_error: bool = True) -> None:
        self.config.settings = self.settings
        try:
            save_config(self.config)
        except ConfigError as exc:
            log.error("Не удалось сохранить конфигурацию: %s", exc)
            if show_error:
                QMessageBox.critical(self, "Ошибка сохранения", str(exc))

    def _warn_running(self) -> None:
        QMessageBox.information(
            self,
            "Майнер работает",
            "Остановите майнер, чтобы изменить аккаунты, каналы, действия или прокси. "
            "Приоритет просмотра можно менять на ходу.",
        )

    # ------------------------------------------------------------------
    # Закрытие
    # ------------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        running = self._engine is not None and self._engine.is_running
        if (
            not self._quitting
            and running
            and self.settings.minimize_to_tray
            and self.tray is not None
        ):
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.tray.showMessage(
                    "T-Miner",
                    "Приложение свёрнуто в трей и продолжает работать.",
                    QSystemTrayIcon.MessageIcon.Information,
                    4000,
                )
            return

        if not self._quitting and running:
            answer = QMessageBox.question(
                self,
                "Выход",
                "Майнер ещё работает. Остановить его и выйти?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return

        self._quitting = True
        self._save_state()
        if self._engine is not None:
            self._engine.stop()
            self._engine.wait(2.5)
        self._save_config(show_error=False)
        if self.tray is not None:
            self.tray.hide()
        event.accept()

    # ------------------------------------------------------------------
    # Мелочи
    # ------------------------------------------------------------------

    @staticmethod
    def _format_number(value: int | float) -> str:
        try:
            return f"{int(value):,}".replace(",", " ")
        except (TypeError, ValueError):
            return "—"

    @staticmethod
    def _format_duration(seconds: float) -> str:
        total = max(0, int(seconds))
        hours, remainder = divmod(total, 3600)
        minutes, secs = divmod(remainder, 60)
        if hours:
            return f"{hours} ч {minutes:02d} мин"
        if minutes:
            return f"{minutes} мин {secs:02d} с"
        return f"{secs} с"

    @staticmethod
    def _channels_word(count: int) -> str:
        if count % 10 == 1 and count % 100 != 11:
            return "канал"
        if 2 <= count % 10 <= 4 and not (12 <= count % 100 <= 14):
            return "канала"
        return "каналов"


__all__ = ["MainWindow"]
