"""Диалоги приложения: аккаунт, канал, массовое добавление, настройки."""

from __future__ import annotations

import threading
import time
import webbrowser
from typing import Any

from PySide6.QtCore import QThread, QTimer, QUrl, Signal, Qt
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from miner import __version__, paths
from miner.constants import TV_CLIENT_ID
from miner.gql import check_account
from miner.history import (
    aggregate_channel,
    latest_session_start,
    load_records,
    reason_label,
)
from miner.models import (
    ACTIVE_ACTIONS,
    ACTION_SETTING_KEYS,
    AccountConfig,
    AppSettings,
    ChannelConfig,
    ValidationError,
    normalize_login,
    normalize_proxy,
    normalize_token,
    split_logins,
)
from miner.state import new_session_state
from miner.tv_auth import DeviceAuthError, DeviceCode, run_device_login

from .icons import icon, logo_pixmap
from .theme import AMBER, BLUE, BORDER, DIM, GREEN, MUTED, PURPLE, PURPLE_LIGHT, RED
from .widgets import (
    ActionEditor,
    CheckBox,
    ComboBox,
    DoubleSpinBox,
    SpinBox,
    StatCard,
    ToggleCard,
    make_button,
)


TOKEN_HELP_HTML = (
    "<b>Два способа входа</b><br><br>"
    "<b>1. «Войти через Twitch (код)» — рекомендуется.</b><br>"
    "Работает всё: баланс, просмотр, пассивные баллы, <b>бонусы, прогнозы, рейды и дропсы</b>. "
    "Нажмите кнопку — откроется окно с кодом; откройте twitch.tv/activate и введите код — "
    "это нужно сделать один раз.<br><br>"
    "<b>2. Токен из браузера (cookie auth-token).</b><br>"
    "Работают: баланс, статусы каналов, просмотр и <b>пассивные баллы за просмотр</b>.<br>"
    "Не работают: <b>бонусы, прогнозы, рейды и дропсы</b> — Twitch отклоняет эти действия.<br><br>"
    "<b>Как скопировать токен из браузера</b><br>"
    "1. Войдите на <b>twitch.tv</b> в браузере.<br>"
    "2. Нажмите F12 → вкладка <b>Application</b> (или Storage).<br>"
    "3. Cookies → <b>https://www.twitch.tv</b>.<br>"
    "4. Скопируйте значение cookie <b>auth-token</b>.<br><br>"
    "Токен даёт полный доступ к аккаунту — никому его не передавайте. "
    "Здесь он хранится локально и шифруется средствами Windows."
)


class _BaseDialog(QDialog):
    def __init__(
        self,
        title: str,
        subtitle: str = "",
        parent: QWidget | None = None,
        *,
        icon_name: str | None = None,
        scrollable: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(600)
        self.resize(640, 420)
        self.setSizeGripEnabled(False)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 18)
        root.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(12)
        badge = QLabel()
        badge.setFixedSize(42, 42)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if icon_name is None:
            badge.setPixmap(logo_pixmap(42))
        else:
            badge.setPixmap(icon(icon_name, PURPLE_LIGHT).pixmap(20, 20))
            badge.setStyleSheet(
                f"background: rgba(145, 70, 255, 0.16);"
                f"border: 1px solid rgba(145, 70, 255, 0.36);"
                "border-radius: 13px;"
            )
        self.header_badge = badge
        header.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)

        titles = QVBoxLayout()
        titles.setSpacing(2)
        header_label = QLabel(title)
        header_label.setObjectName("SectionTitle")
        titles.addWidget(header_label)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("Muted")
            sub.setWordWrap(True)
            sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            titles.addWidget(sub)
        header.addLayout(titles, 1)
        root.addLayout(header)

        container = QWidget()
        container.setObjectName("DialogBody")
        self.content = QVBoxLayout(container)
        self.content.setSpacing(12)
        self._scroll: QScrollArea | None = None
        if scrollable:
            self.content.setContentsMargins(0, 2, 6, 2)
            self._scroll = QScrollArea()
            self._scroll.setWidgetResizable(True)
            self._scroll.setFrameShape(QFrame.Shape.NoFrame)
            self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self._scroll.setWidget(container)
            root.addWidget(self._scroll, 1)
        else:
            self.content.setContentsMargins(0, 0, 0, 0)
            root.addWidget(container, 1)
        self._footer = QVBoxLayout()
        self._footer.setSpacing(10)
        root.addLayout(self._footer)
        self._root = root

    def add_footer(self, accept_text: str = "Сохранить") -> None:
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = make_button("Отмена", variant="ghost")
        cancel.clicked.connect(self.reject)
        accept = make_button(accept_text, variant="primary")
        accept.setMinimumWidth(128)
        accept.setDefault(True)
        accept.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(accept)
        self._footer.addLayout(row)

    def add_divider(self) -> None:
        line = QFrame()
        line.setObjectName("Divider")
        line.setFrameShape(QFrame.Shape.HLine)
        self.content.addWidget(line)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._fit_and_center()

    def _fit_and_center(self) -> None:
        """Вписать диалог в экран и отцентрировать над родительским окном."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        max_width = max(460, available.width() - 40)
        max_height = max(340, available.height() - 56)
        self.setMinimumWidth(min(self.minimumWidth(), max_width))
        width = min(max(self.width(), self.minimumWidth()), max_width)
        height = min(max(self.height(), 320), max_height)
        if width != self.width() or height != self.height():
            self.resize(width, height)

        # Примерная рамка окна: заголовок и тонкие края.
        frame_width = width + 16
        frame_height = height + 40
        parent = self.parentWidget()
        if parent is not None and parent.isVisible():
            anchor = parent.window().frameGeometry().center()
        else:
            anchor = available.center()
        x = anchor.x() - frame_width // 2
        y = anchor.y() - frame_height // 2
        margin = 8
        x = max(available.left() + margin, min(x, available.right() - frame_width - margin))
        y = max(available.top() + margin, min(y, available.bottom() - frame_height - margin))
        self.move(x, y)


def _form() -> QFormLayout:
    form = QFormLayout()
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
    form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    form.setHorizontalSpacing(16)
    form.setVerticalSpacing(10)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    return form


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("Dim")
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return label


class TokenCheckThread(QThread):
    ok = Signal(dict)
    failed = Signal(str)

    def __init__(self, token: str, proxy: str, client_id: str, language: str = "en") -> None:
        super().__init__()
        self._token = token
        self._proxy = proxy
        self._client_id = client_id
        self._language = language

    def run(self) -> None:  # noqa: D401
        import asyncio

        try:
            user = asyncio.run(
                check_account(
                    self._token,
                    client_id=self._client_id,
                    proxy=self._proxy,
                    language=self._language,
                )
            )
            self.ok.emit(user)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class DeviceLoginThread(QThread):
    """Вход через TV-клиент: получает код, ждёт подтверждения, проверяет токен."""

    codeReady = Signal(str, str)
    tokenReady = Signal(str, dict)
    failed = Signal(str)
    statusChanged = Signal(str)

    def __init__(self, proxy: str, device_id: str) -> None:
        super().__init__()
        self._proxy = proxy
        self._device_id = device_id
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:  # noqa: D401
        import asyncio

        try:
            body = asyncio.run(
                run_device_login(
                    device_id=self._device_id,
                    proxy=self._proxy,
                    on_code=lambda code: self.codeReady.emit(code.user_code, code.verification_uri),
                    should_stop=self._stop.is_set,
                    on_status=lambda text: self.statusChanged.emit(text),
                )
            )
            token = str(body.get("access_token") or "")
            if not token:
                raise DeviceAuthError("Twitch не вернул токен.")
            user = asyncio.run(
                check_account(token, client_id=TV_CLIENT_ID, proxy=self._proxy)
            )
            if self._stop.is_set():
                return
            self.tokenReady.emit(token, user)
        except Exception as exc:  # noqa: BLE001
            if not self._stop.is_set():
                self.failed.emit(str(exc))


class DeviceLoginDialog(_BaseDialog):
    """Отдельное окно входа по коду: код всегда на виду, не нужно скроллить."""

    _CODE_WAIT_STYLE = (
        "background: rgba(145, 70, 255, 0.10);"
        "border: 1px solid rgba(145, 70, 255, 0.30);"
        "border-radius: 12px;"
        "color: #9A9AAC;"
        "font-size: 14pt;"
        "font-weight: 600;"
        "padding: 10px;"
    )
    _CODE_READY_STYLE = (
        "background: rgba(145, 70, 255, 0.16);"
        "border: 1px solid rgba(145, 70, 255, 0.60);"
        "border-radius: 12px;"
        "color: #F3F3F7;"
        "font-size: 30pt;"
        "font-weight: 700;"
        "padding: 10px;"
    )

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        proxy: str = "",
        device_id: str = "",
        autostart: bool = True,
    ) -> None:
        super().__init__(
            "Вход через Twitch",
            "Откройте twitch.tv/activate и введите код из этого окна. "
            "После подтверждения окно закроется автоматически.",
            parent,
            icon_name="bolt",
            scrollable=False,
        )
        self.setMinimumWidth(560)
        self.resize(600, 500)
        self._proxy = proxy
        self._device_id = device_id
        self._thread: DeviceLoginThread | None = None
        self._code = ""
        self.result_token = ""
        self.result_user: dict = {}

        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 18, 20, 18)
        card_layout.setSpacing(10)

        step1 = QLabel("1. Откройте страницу активации Twitch")
        step1.setStyleSheet("font-weight: 600;")
        card_layout.addWidget(step1)
        self.open_button = make_button(
            "Открыть twitch.tv/activate", icon_name="play", variant="primary"
        )
        self.open_button.clicked.connect(self._open_activate)
        open_row = QHBoxLayout()
        open_row.addWidget(self.open_button)
        open_row.addStretch(1)
        card_layout.addLayout(open_row)

        step2 = QLabel("2. Введите этот код:")
        step2.setStyleSheet("font-weight: 600; margin-top: 6px;")
        card_layout.addWidget(step2)
        self.code_label = QLabel("Получаю код…")
        self.code_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.code_label.setMinimumHeight(78)
        self.code_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.code_label.setStyleSheet(self._CODE_WAIT_STYLE)
        card_layout.addWidget(self.code_label)

        step3 = QLabel(
            "3. Подтвердите вход в аккаунте Twitch — токен подставится в форму автоматически."
        )
        step3.setObjectName("Dim")
        step3.setWordWrap(True)
        card_layout.addWidget(step3)
        self.content.addWidget(card)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.copy_button = make_button("Скопировать код", icon_name="copy")
        self.copy_button.setEnabled(False)
        self.copy_button.clicked.connect(self._copy_code)
        actions.addWidget(self.copy_button)
        self.retry_button = make_button("Получить новый код", icon_name="refresh")
        self.retry_button.clicked.connect(self._start)
        self.retry_button.hide()
        actions.addWidget(self.retry_button)
        actions.addStretch(1)
        self.content.addLayout(actions)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet(f"color: {MUTED};")
        self.content.addWidget(self.status_label)
        self.content.addStretch(1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.cancel_button = make_button("Отмена", variant="ghost")
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)
        self._footer.addLayout(footer)

        if autostart:
            self._start()

    # --- запуск и остановка -------------------------------------------------

    def _start(self) -> None:
        if self._thread is not None and self._thread.isRunning():
            return
        self._code = ""
        self.result_token = ""
        self.result_user = {}
        self.code_label.setText("Получаю код…")
        self.code_label.setStyleSheet(self._CODE_WAIT_STYLE)
        self.copy_button.setEnabled(False)
        self.retry_button.hide()
        self._set_status("Запрашиваю код входа у Twitch…", MUTED)
        thread = DeviceLoginThread(self._proxy, self._device_id)
        self._thread = thread
        thread.codeReady.connect(self._on_code)
        thread.tokenReady.connect(self._on_token)
        thread.failed.connect(self._on_failed)
        thread.statusChanged.connect(self._on_thread_status)
        thread.finished.connect(self._on_finished)
        thread.start()

    def _stop_thread(self) -> None:
        thread = self._thread
        self._thread = None
        if thread is not None and thread.isRunning():
            thread.stop()
            if not thread.wait(5000):
                thread.terminate()
                thread.wait(500)

    def done(self, result: int) -> None:  # noqa: D401
        self._stop_thread()
        super().done(result)

    # --- события потока -----------------------------------------------------

    def _on_code(self, user_code: str, _uri: str) -> None:
        self._code = user_code
        self.code_label.setText(user_code)
        self.code_label.setStyleSheet(self._CODE_READY_STYLE)
        self.copy_button.setEnabled(True)
        QApplication.clipboard().setText(user_code)
        self._set_status(
            "Код готов и скопирован в буфер обмена. Введите его на twitch.tv/activate "
            "и подтвердите вход.",
            PURPLE_LIGHT,
        )

    def _on_thread_status(self, text: str) -> None:
        if self._code and "Ожидаю подтверждения" in text:
            self._set_status(
                "Код готов и скопирован в буфер обмена. Ожидаю подтверждения на "
                "twitch.tv/activate…",
                PURPLE_LIGHT,
            )
            return
        self._set_status(text, MUTED)

    def _on_token(self, token: str, user: dict) -> None:
        self.result_token = token
        self.result_user = dict(user or {})
        self._set_status("Вход выполнен!", GREEN)
        self.accept()

    def _on_failed(self, message: str) -> None:
        self._set_status(f"Не удалось войти: {message}", RED)
        self.retry_button.show()
        if not self._code:
            self.code_label.setText("Код не получен")
            self.code_label.setStyleSheet(self._CODE_WAIT_STYLE)

    def _on_finished(self) -> None:
        self._thread = None

    # --- кнопки -------------------------------------------------------------

    def _open_activate(self) -> None:
        QDesktopServices.openUrl(QUrl("https://www.twitch.tv/activate"))

    def _copy_code(self) -> None:
        if not self._code:
            return
        QApplication.clipboard().setText(self._code)
        self._set_status(
            "Код скопирован в буфер обмена. Введите его на twitch.tv/activate.", GREEN
        )

    def _set_status(self, text: str, color: str) -> None:
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color: {color};")


class AccountDialog(_BaseDialog):
    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        account: AccountConfig | None = None,
        settings: AppSettings | None = None,
    ) -> None:
        title = "Редактировать аккаунт" if account else "Добавить аккаунт"
        subtitle = (
            "Токен хранится на этом компьютере и защищён Windows. "
            "Бонусы, прогнозы, рейды и дропсы работают в режиме «Войти через Twitch (код)»."
            if account
            else "«Войти через Twitch (код)» — работают все действия. "
            "Токен из браузера — баланс, статусы, просмотр и пассивные баллы."
        )
        super().__init__(title, subtitle, parent)
        self.setMinimumWidth(640)
        self.resize(700, 940)
        self._account = account
        self._settings = settings or AppSettings()
        self._thread: TokenCheckThread | None = None
        self._auth_type = account.auth_type if account else "web"
        self._avatar_url = account.avatar_url if account else ""
        self._last_check_ok = False

        form = _form()
        self.name_edit = QLineEdit(account.name if account else "")
        self.name_edit.setPlaceholderText("Например, основной аккаунт")
        form.addRow("Название", self.name_edit)

        token_row = QHBoxLayout()
        self.token_edit = QLineEdit(account.token if account else "")
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText("cookie auth-token: баланс, просмотр, пассивные баллы")
        self.token_edit.textEdited.connect(self._on_token_edited)
        token_row.addWidget(self.token_edit, 1)
        self.show_token = make_button("Показать")
        self.show_token.setCheckable(True)
        self.show_token.toggled.connect(self._toggle_token)
        token_row.addWidget(self.show_token)
        token_wrap = QWidget()
        token_wrap.setLayout(token_row)
        token_row.setContentsMargins(0, 0, 0, 0)
        form.addRow("Токен из браузера", token_wrap)

        token_help = QHBoxLayout()
        token_help.setContentsMargins(0, 0, 0, 0)
        token_help.setSpacing(8)
        self.device_button = make_button(
            "Войти через Twitch (код)",
            icon_name="bolt",
            variant="primary",
            tooltip="Работает всё: бонусы, прогнозы, просмотр и баланс. Код вводится один раз на twitch.tv/activate",
        )
        self.device_button.clicked.connect(self._start_device_login)
        token_help.addWidget(self.device_button)
        help_link = make_button("Где взять токен?", variant="ghost")
        help_link.setCursor(Qt.CursorShape.PointingHandCursor)
        help_link.clicked.connect(self._show_token_help)
        token_help.addWidget(help_link)
        token_help.addStretch(1)
        token_help_wrap = QWidget()
        token_help_wrap.setLayout(token_help)
        form.addRow("", token_help_wrap)
        self.auth_hint = _hint("")
        form.addRow("", self.auth_hint)
        self._update_auth_hint()

        self.proxy_edit = QLineEdit(account.proxy if account else "")
        self.proxy_edit.setPlaceholderText("http://user:pass@host:8080 — необязательно")
        form.addRow("Прокси аккаунта", self.proxy_edit)
        form.addRow(
            "",
            _hint("Прокси используется для всех каналов этого аккаунта: HTTP, HTTPS или SOCKS5."),
        )

        self.enabled_check = CheckBox("Аккаунт активен")
        self.enabled_check.setChecked(account.enabled if account else True)
        form.addRow("", self.enabled_check)
        self.content.addLayout(form)

        actions_label = QLabel("Активные действия аккаунта")
        actions_label.setStyleSheet("font-weight: 600; margin-top: 4px;")
        self.content.addWidget(actions_label)
        self.actions_editor = ActionEditor(
            {
                action: getattr(account, action, None) if account is not None else None
                for action in ACTIVE_ACTIONS
            },
            inherit_label="Как в общих",
            inherit_values={
                action: bool(getattr(self._settings, ACTION_SETTING_KEYS[action], False))
                for action in ACTIVE_ACTIONS
            },
        )
        self.content.addWidget(self.actions_editor)
        self.content.addWidget(
            _hint(
                "Итоговое действие: канал → аккаунт → общие настройки. "
                "«Как в общих» использует значение из вкладки «Действия»."
            )
        )

        if account is None:
            self.add_divider()
            channels_label = QLabel("Каналы")
            channels_label.setStyleSheet("font-weight: 600;")
            self.content.addWidget(channels_label)
            self.channels_edit = QPlainTextEdit()
            self.channels_edit.setPlaceholderText(
                "fps_shaka\nxqc\nhttps://www.twitch.tv/example\n\nМожно вставлять ссылки и список через запятую."
            )
            self.channels_edit.setFixedHeight(110)
            self.content.addWidget(self.channels_edit)
            self.content.addWidget(_hint("Каналы можно добавить позже в главном окне."))
        else:
            self.channels_edit = None

        self.add_divider()
        check_row = QHBoxLayout()
        self.check_button = make_button("Проверить токен", icon_name="refresh", variant="success")
        self.check_button.clicked.connect(self._check_token)
        check_row.addWidget(self.check_button)
        self.check_status = QLabel("")
        self.check_status.setWordWrap(True)
        check_row.addWidget(self.check_status, 1)
        self.content.addLayout(check_row)

        self.add_footer("Сохранить")

    def _toggle_token(self, shown: bool) -> None:
        self.token_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password
        )
        self.show_token.setText("Скрыть" if shown else "Показать")

    # --- вход через TV-клиент (device code) ---------------------------------

    def _update_auth_hint(self) -> None:
        if self._auth_type == "tv":
            self.auth_hint.setText(
                "Режим «Вход через Twitch (код)»:\n"
                "• баланс, статусы, просмотр и пассивные баллы за просмотр;\n"
                "• бонусы, прогнозы, рейды и дропсы — Twitch их не блокирует."
            )
        else:
            self.auth_hint.setText(
                "Режим «Токен из браузера»:\n"
                "• баланс, статусы, просмотр и пассивные баллы за просмотр;\n"
                "• НЕ работают бонусы, прогнозы, рейды и дропсы — Twitch отклоняет их (integrity-check).\n"
                "Чтобы работало всё, нажмите «Войти через Twitch (код)»."
            )

    def _on_token_edited(self, _text: str) -> None:
        if self._auth_type != "web":
            self._auth_type = "web"
            self._update_auth_hint()

    def _start_device_login(self) -> None:
        try:
            proxy = normalize_proxy(self.proxy_edit.text())
        except ValidationError as exc:
            self._set_check_status(str(exc), RED)
            return
        device_id = new_session_state().device_id
        dialog = DeviceLoginDialog(self, proxy=proxy, device_id=device_id)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result_token:
            self._on_device_token(dialog.result_token, dialog.result_user)
        else:
            self._set_check_status("Вход через Twitch отменён.", MUTED)

    def _on_device_token(self, token: str, user: dict) -> None:
        self.token_edit.setText(token)
        self._auth_type = "tv"
        self._avatar_url = str(user.get("avatar_url") or self._avatar_url)
        self._update_auth_hint()
        self._last_check_ok = True
        login = str(user.get("login") or "")
        display = str(user.get("display_name") or login)
        if display:
            self._set_check_status(
                f"Вход выполнен: {display} (@{login}). Нажмите «Сохранить».", GREEN
            )
        else:
            self._set_check_status("Вход выполнен. Нажмите «Сохранить».", GREEN)
        if not self.name_edit.text().strip() and display:
            self.name_edit.setText(display)

    def _show_token_help(self) -> None:
        QMessageBox.information(
            self,
            "Способы входа",
            TOKEN_HELP_HTML,
        )

    def _check_token(self) -> None:
        if self._thread is not None and self._thread.isRunning():
            return
        try:
            token = normalize_token(self.token_edit.text())
            proxy = normalize_proxy(self.proxy_edit.text())
        except ValidationError as exc:
            self._set_check_status(str(exc), RED)
            return
        if not token:
            self._set_check_status("Вставьте OAuth-токен.", RED)
            return
        self.check_button.setEnabled(False)
        self.check_button.setText("Проверяю…")
        self._set_check_status("Подключаюсь к Twitch…", MUTED)
        client_id = TV_CLIENT_ID if self._auth_type == "tv" else self._settings.client_id
        self._thread = TokenCheckThread(token, proxy, client_id, self._settings.language)
        self._thread.ok.connect(self._on_check_ok)
        self._thread.failed.connect(self._on_check_failed)
        self._thread.finished.connect(self._on_check_finished)
        self._thread.start()

    def _on_check_ok(self, user: dict) -> None:
        self._last_check_ok = True
        self._avatar_url = str(user.get("avatar_url") or self._avatar_url)
        login = user.get("login") or ""
        display = user.get("display_name") or login
        if self._auth_type == "web":
            self._set_check_status(
                f"Токен рабочий: {display} (@{login}). Работают баланс, статусы, просмотр и "
                "пассивные баллы за просмотр. Бонусы, прогнозы, рейды и дропсы — не работают: для них "
                "нажмите «Войти через Twitch (код)».",
                GREEN,
            )
        else:
            self._set_check_status(
                f"Токен рабочий: {display} (@{login}). Работает всё: баланс, просмотр, "
                "бонусы, прогнозы, рейды и дропсы.",
                GREEN,
            )
        if not self.name_edit.text().strip() and display:
            self.name_edit.setText(display)

    def _on_check_failed(self, message: str) -> None:
        self._last_check_ok = False
        self._set_check_status(f"Не удалось: {message}", RED)

    def _on_check_finished(self) -> None:
        self.check_button.setEnabled(True)
        self.check_button.setText("Проверить токен")

    def _set_check_status(self, text: str, color: str) -> None:
        self.check_status.setText(text)
        self.check_status.setStyleSheet(f"color: {color};")

    def accept(self) -> None:
        try:
            token = normalize_token(self.token_edit.text())
            if not token:
                raise ValidationError("Укажите OAuth-токен.")
            proxy = normalize_proxy(self.proxy_edit.text())
            name = self.name_edit.text().strip() or "Аккаунт"
            channels: list[ChannelConfig] = []
            if self.channels_edit is not None:
                channels = [ChannelConfig(login=login) for login in split_logins(self.channels_edit.toPlainText())]
            if self._account is not None:
                channels = self._account.channels
            actions = self.actions_editor.values()
            self.result_account = AccountConfig(
                id=self._account.id if self._account else AccountConfig.new_id(),
                name=name,
                token=token,
                channels=channels,
                proxy=proxy,
                enabled=self.enabled_check.isChecked(),
                auth_type=self._auth_type,
                claim=actions["claim"],
                watch=actions["watch"],
                predictions=actions["predictions"],
                raids=actions["raids"],
                drops=actions["drops"],
                avatar_url=self._avatar_url,
            )
        except ValidationError as exc:
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return
        super().accept()


class ChannelDialog(_BaseDialog):
    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        channel: ChannelConfig | None = None,
        existing: set[str] | None = None,
        settings: AppSettings | None = None,
        account: AccountConfig | None = None,
    ) -> None:
        title = "Редактировать канал" if channel else "Добавить канал"
        super().__init__(title, parent=parent, icon_name="play")
        self.setMinimumWidth(620)
        self.resize(660, 900)
        self._channel = channel
        self._existing = existing or set()
        settings = settings or AppSettings()

        form = _form()
        self.login_edit = QLineEdit(channel.login if channel else "")
        self.login_edit.setPlaceholderText("логин канала или ссылка twitch.tv/…")
        if channel is not None:
            self.login_edit.setEnabled(False)
        form.addRow("Канал", self.login_edit)

        self.note_edit = QLineEdit(channel.note if channel else "")
        self.note_edit.setPlaceholderText("необязательно")
        form.addRow("Заметка", self.note_edit)

        self.priority_spin = SpinBox()
        self.priority_spin.setRange(0, 5)
        self.priority_spin.setSpecialValueText("обычный")
        self.priority_spin.setSuffix(" из 5")
        self.priority_spin.setToolTip(
            "Чем выше приоритет, тем раньше канал займёт слот просмотра, когда "
            "живых каналов больше, чем слотов, и тем позже будет вытеснен другим каналом."
        )
        self.priority_spin.setValue(channel.priority if channel else 0)
        form.addRow("Приоритет", self.priority_spin)
        self.content.addLayout(form)

        self.add_divider()
        self.enabled_check = CheckBox("Канал активен")
        self.enabled_check.setChecked(channel.enabled if channel else True)
        self.content.addWidget(self.enabled_check)

        actions_label = QLabel("Активные действия канала")
        actions_label.setStyleSheet("font-weight: 600; margin-top: 4px;")
        self.content.addWidget(actions_label)
        if account is not None:
            inherited = {
                action: account.effective_action(action, settings) for action in ACTIVE_ACTIONS
            }
            inherit_label = "Как у аккаунта"
        else:
            inherited = {
                action: bool(getattr(settings, ACTION_SETTING_KEYS[action], False))
                for action in ACTIVE_ACTIONS
            }
            inherit_label = "Как в общих"
        self.actions_editor = ActionEditor(
            {
                action: getattr(channel, action, None) if channel is not None else None
                for action in ACTIVE_ACTIONS
            },
            inherit_label=inherit_label,
            inherit_values=inherited,
        )
        self.content.addWidget(self.actions_editor)
        self.content.addWidget(
            _hint(
                "Приоритет 1–5 помогает, когда живых каналов больше, чем слотов "
                "просмотра: сначала занимаются слоты каналов с высоким приоритетом. "
                "Если живых каналов не больше, чем слотов, смотрятся все. "
                "«Обычный» — очередь по кругу.\n"
                "Действия можно переопределить для канала: итог берётся из канала, "
                "затем аккаунта, затем общих настроек."
            )
        )
        self.add_footer("Сохранить")

    def accept(self) -> None:
        try:
            login = normalize_login(self.login_edit.text())
            if self._channel is None and login in self._existing:
                raise ValidationError(f"Канал @{login} уже добавлен в этот аккаунт.")
            actions = self.actions_editor.values()
            self.result_channel = ChannelConfig(
                login=login,
                enabled=self.enabled_check.isChecked(),
                claim=actions["claim"],
                watch=actions["watch"],
                note=self.note_edit.text().strip(),
                priority=self.priority_spin.value(),
                predictions=actions["predictions"],
                raids=actions["raids"],
                drops=actions["drops"],
                avatar_url=self._channel.avatar_url if self._channel else "",
            )
        except ValidationError as exc:
            QMessageBox.warning(self, "Проверьте данные", str(exc))
            return
        super().accept()


class ChannelStatsDialog(_BaseDialog):
    WINDOWS = (
        ("Текущая сессия", "session"),
        ("24 часа", "24h"),
        ("7 дней", "7d"),
        ("30 дней", "30d"),
    )

    def __init__(
        self,
        account: AccountConfig,
        channel: ChannelConfig,
        parent: QWidget | None = None,
        *,
        session_start: float | None = None,
        running: bool = False,
    ) -> None:
        super().__init__(
            "Статистика канала",
            f"@{channel.login} · {account.name}",
            parent,
            icon_name="chart",
        )
        self._account = account
        self._channel = channel
        self._session_start = session_start
        self._running = running
        self.setMinimumWidth(700)
        self.resize(780, 840)

        top = QHBoxLayout()
        period_label = QLabel("Период")
        period_label.setObjectName("Muted")
        top.addWidget(period_label)
        self.window_combo = ComboBox()
        self.window_combo.setFixedWidth(190)
        for text, key in self.WINDOWS:
            self.window_combo.addItem(text, key)
        top.addWidget(self.window_combo)
        top.addStretch(1)
        self.content.addLayout(top)

        summary = QFrame()
        summary.setObjectName("Card")
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(18, 14, 18, 14)
        summary_layout.setSpacing(1)
        points_title = QLabel("ПОЛУЧЕНО БАЛЛОВ")
        points_title.setObjectName("CardTitle")
        summary_layout.addWidget(points_title)
        self.points_value = QLabel("0")
        self.points_value.setStyleSheet(
            f"color: {PURPLE_LIGHT}; font-size: 28pt; font-weight: 700;"
        )
        summary_layout.addWidget(self.points_value)
        self.points_hint = QLabel("за текущую сессию")
        self.points_hint.setObjectName("CardHint")
        summary_layout.addWidget(self.points_hint)
        self.content.addWidget(summary)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self.card_bonus = StatCard(
            "Бонусы", "0", "сундуков собрано", accent=AMBER, icon_name="bolt"
        )
        self.card_raids = StatCard(
            "Рейды", "0", "участий", accent="#FF8A65", icon_name="flag"
        )
        self.card_predictions = StatCard(
            "Прогнозы", "0", "участий", accent=BLUE, icon_name="chart"
        )
        self.card_bets = StatCard(
            "Ставки", "0", "0 побед · 0 поражений", accent=GREEN, icon_name="play"
        )
        for index, card in enumerate(
            (self.card_bonus, self.card_raids, self.card_predictions, self.card_bets)
        ):
            grid.addWidget(card, index // 2, index % 2)
        self.content.addLayout(grid)

        breakdown = QFrame()
        breakdown.setObjectName("Card")
        breakdown_layout = QVBoxLayout(breakdown)
        breakdown_layout.setContentsMargins(16, 12, 16, 14)
        breakdown_layout.setSpacing(9)
        breakdown_title = QLabel("ЗА ЧТО НАЧИСЛЕНЫ БАЛЛЫ")
        breakdown_title.setObjectName("CardTitle")
        breakdown_layout.addWidget(breakdown_title)
        self.breakdown_layout = QVBoxLayout()
        self.breakdown_layout.setSpacing(8)
        breakdown_layout.addLayout(self.breakdown_layout)
        self.content.addWidget(breakdown)

        self.content.addWidget(
            _hint(
                "Баллы учитываются по событиям Twitch, которые видит майнер. "
                "Twitch не отдаёт историю начислений через API, поэтому, пока "
                "приложение закрыто, события не записываются. Опросы не "
                "поддерживаются — они не начисляют баллы."
            )
        )

        footer = QHBoxLayout()
        footer.addStretch(1)
        close_button = make_button("Закрыть", variant="primary")
        close_button.setMinimumWidth(120)
        close_button.clicked.connect(self.accept)
        footer.addWidget(close_button)
        self._footer.addLayout(footer)

        self._timer = QTimer(self)
        self._timer.setInterval(5000)
        self._timer.timeout.connect(self._refresh)
        self._timer.start()
        self.finished.connect(self._timer.stop)
        self.window_combo.currentIndexChanged.connect(self._refresh)
        self._refresh()

    def _period(self) -> tuple[list[dict[str, Any]], float, str]:
        now = time.time()
        key = str(self.window_combo.currentData() or "session")
        records = load_records(self._account.id)
        if key == "session":
            since = self._session_start
            if since is None:
                since = latest_session_start(records)
            if since is None:
                return records, now, "нет данных о сессии"
            label = "за текущую сессию" if self._running else "за последнюю сессию"
            return records, float(since), label
        if key == "24h":
            return records, now - 86400.0, "за последние 24 часа"
        if key == "7d":
            return records, now - 7 * 86400.0, "за последние 7 дней"
        return records, now - 30 * 86400.0, "за последние 30 дней"

    def _refresh(self) -> None:
        records, since, label = self._period()
        stats = aggregate_channel(records, self._channel.login, since)
        total = int(stats["points_total"])
        self.points_value.setText(f"+{total:,}".replace(",", " ") if total else "0")
        self.points_hint.setText(
            f"{label} · начислений: {int(stats['points_events'])}"
        )

        claims = int(stats["claims"])
        claim_points = int(stats["claim_points"])
        self.card_bonus.set_value(
            str(claims),
            f"{claim_points} баллов" if claim_points else "сундуков собрано",
        )
        self.card_raids.set_value(str(int(stats["raids"])), "участий")
        self.card_predictions.set_value(
            str(int(stats["predictions"])), f"ставок: {int(stats['bets'])}"
        )
        self.card_bets.set_value(
            str(int(stats["bets"])),
            f"{int(stats['wins'])} побед · {int(stats['losses'])} поражений",
        )

        self._clear_layout(self.breakdown_layout)
        by_reason = {
            code: amount
            for code, amount in stats["points_by_reason"].items()
            if isinstance(amount, int) and amount > 0
        }
        if not by_reason:
            empty = QLabel("За выбранный период начислений не было")
            empty.setObjectName("Dim")
            self.breakdown_layout.addWidget(empty)
            return
        denominator = sum(by_reason.values()) or 1
        for code, amount in sorted(by_reason.items(), key=lambda item: item[1], reverse=True):
            row = QHBoxLayout()
            row.setSpacing(8)
            name = QLabel(reason_label(code))
            name.setStyleSheet("font-size: 9.5pt;")
            row.addWidget(name, 1)
            value = QLabel(f"+{amount:,}".replace(",", " "))
            value.setStyleSheet("font-weight: 600;")
            row.addWidget(value, 0, Qt.AlignmentFlag.AlignRight)
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(max(1, int(amount * 100 / denominator)))
            bar.setFixedHeight(7)
            bar.setTextVisible(False)
            block = QVBoxLayout()
            block.setSpacing(3)
            block.addLayout(row)
            block.addWidget(bar)
            self.breakdown_layout.addLayout(block)

    @staticmethod
    def _clear_layout(layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            child = item.layout()
            if child is not None:
                ChannelStatsDialog._clear_layout(child)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()


class BulkChannelsDialog(_BaseDialog):
    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        settings: AppSettings | None = None,
        account: AccountConfig | None = None,
    ) -> None:
        super().__init__(
            "Добавить каналы списком",
            "Вставьте логины или ссылки — по одному в строке. Дубликаты будут пропущены.",
            parent,
            icon_name="plus",
        )
        settings = settings or AppSettings()
        self.channels_edit = QPlainTextEdit()
        self.channels_edit.setPlaceholderText(
            "fps_shaka\nxqc\nhttps://www.twitch.tv/example\n\nМожно через запятую или пробел."
        )
        self.channels_edit.setMinimumHeight(160)
        self.content.addWidget(self.channels_edit)

        actions_label = QLabel("Действия для добавляемых каналов")
        actions_label.setStyleSheet("font-weight: 600; margin-top: 4px;")
        self.content.addWidget(actions_label)
        if account is not None:
            inherited = {
                action: account.effective_action(action, settings) for action in ACTIVE_ACTIONS
            }
            inherit_label = "Как у аккаунта"
        else:
            inherited = {
                action: bool(getattr(settings, ACTION_SETTING_KEYS[action], False))
                for action in ACTIVE_ACTIONS
            }
            inherit_label = "Как в общих"
        self.actions_editor = ActionEditor(
            {action: None for action in ACTIVE_ACTIONS},
            inherit_label=inherit_label,
            inherit_values=inherited,
        )
        self.content.addWidget(self.actions_editor)
        self.add_footer("Добавить")
        self.resize(660, 840)

    def accept(self) -> None:
        text = self.channels_edit.toPlainText()
        if not text.strip():
            QMessageBox.warning(self, "Проверьте данные", "Вставьте хотя бы один канал.")
            return
        logins: list[str] = []
        invalid: list[str] = []
        for chunk in text.replace(",", "\n").splitlines():
            chunk = chunk.strip()
            if not chunk or chunk.startswith("#"):
                continue
            try:
                login = normalize_login(chunk)
            except ValidationError:
                invalid.append(chunk)
                continue
            if login not in logins:
                logins.append(login)
        if invalid:
            QMessageBox.warning(
                self,
                "Некоторые каналы пропущены",
                "Не удалось распознать:\n" + "\n".join(invalid[:12]),
            )
        if not logins:
            return
        actions = self.actions_editor.values()
        self.result_channels = [
            ChannelConfig(
                login=login,
                claim=actions["claim"],
                watch=actions["watch"],
                predictions=actions["predictions"],
                raids=actions["raids"],
                drops=actions["drops"],
            )
            for login in logins
        ]
        super().accept()


class SettingsDialog(_BaseDialog):
    def __init__(self, settings: AppSettings, parent: QWidget | None = None) -> None:
        super().__init__(
            "Настройки",
            "Общие правила действий, интервалы и сеть. Переопределения задаются в аккаунте и канале.",
            parent,
            icon_name="settings",
            scrollable=False,
        )
        self._settings = settings
        self.setMinimumWidth(700)

        tabs = QTabWidget()
        tabs.addTab(self._build_actions_tab(), "Действия")
        tabs.addTab(self._build_general_tab(), "Общие")
        tabs.addTab(self._build_claim_tab(), "Бонусы")
        tabs.addTab(self._build_predictions_tab(), "Прогнозы")
        tabs.addTab(self._build_network_tab(), "Сеть")
        tabs.addTab(self._build_logs_tab(), "Журнал")
        tabs.addTab(self._build_about_tab(), "О программе")
        self.content.addWidget(tabs, 1)
        self.add_footer("Сохранить")
        self.resize(900, 660)

    # --- вкладки -----------------------------------------------------------

    def _build_actions_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(
            _hint(
                "Это общие правила для всех аккаунтов и каналов. В аккаунте и канале "
                "каждое действие можно переопределить: включить или выключить."
            )
        )

        self.claim_bonuses_check = ToggleCard(
            "Бонусы",
            "Автоматически забирать бонусные сундуки на каналах.",
            icon_name="bolt",
            accent=AMBER,
            checked=self._settings.claim_bonuses,
        )
        self.watch_check = ToggleCard(
            "Просмотр",
            "Симулировать просмотр: video-play и minute-watched для пассивных баллов.",
            icon_name="play",
            accent=GREEN,
            checked=self._settings.watch_simulation,
        )
        self.predictions_check = ToggleCard(
            "Прогнозы",
            "Делать ставки в прогнозах каналов незадолго до закрытия окна.",
            icon_name="chart",
            accent=BLUE,
            checked=self._settings.auto_predictions,
        )
        self.raids_check = ToggleCard(
            "Рейды",
            "Присоединяться к рейдам стримера. За рейд обычно начисляют +250 баллов.",
            icon_name="flag",
            accent="#FF8A65",
            checked=self._settings.auto_raids,
        )
        self.drops_check = ToggleCard(
            "Дропсы",
            "Смотреть каналы с активными кампаниями Twitch Drops и забирать награды.",
            icon_name="drops",
            accent=PURPLE_LIGHT,
            checked=self._settings.auto_drops,
        )
        for card in (
            self.claim_bonuses_check,
            self.watch_check,
            self.predictions_check,
            self.raids_check,
            self.drops_check,
        ):
            layout.addWidget(card)

        layout.addWidget(
            _hint(
                "Бонусы, прогнозы, рейды и дропсы — активные действия. Для них нужен вход "
                "«Войти через Twitch (код)». В режиме токена из браузера работают "
                "просмотр и пассивные баллы за просмотр."
            )
        )
        layout.addStretch(1)
        return page

    def _build_general_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        watch_label = QLabel("Просмотр")
        watch_label.setStyleSheet("font-weight: 600;")
        layout.addWidget(watch_label)
        form = _form()

        self.rotate_spin = DoubleSpinBox()
        self.rotate_spin.setRange(0.0, 1440.0)
        self.rotate_spin.setDecimals(0)
        self.rotate_spin.setSuffix(" мин")
        self.rotate_spin.setSpecialValueText("не менять")
        self.rotate_spin.setValue(self._settings.watch_rotate_minutes)
        form.addRow("Смена канала в слоте", self.rotate_spin)

        self.slots_spin = SpinBox()
        self.slots_spin.setRange(1, 4)
        self.slots_spin.setValue(self._settings.watch_slots)
        self.slots_spin.setToolTip(
            "Сколько каналов смотреть одновременно с одного аккаунта. "
            "Рекомендуется 2 — одновременно Twitch больше не засчитывает."
        )
        form.addRow("Одновременных просмотров", self.slots_spin)
        layout.addLayout(form)
        layout.addWidget(
            _hint(
                "Смена канала в слоте освобождает место другому live-каналу с тем же "
                "приоритетом. 0 — не менять до конца эфира.\n"
                "Одновременных просмотров: рекомендуется ставить 2 канала, так как "
                "одновременно Twitch больше не засчитывает."
            )
        )
        self._divider(layout)

        self.tray_check = CheckBox("Сворачивать в трей при закрытии")
        self.tray_check.setChecked(self._settings.minimize_to_tray)
        layout.addWidget(self.tray_check)
        self.start_min_check = CheckBox("Запускать свёрнутым в трей")
        self.start_min_check.setChecked(self._settings.start_minimized)
        layout.addWidget(self.start_min_check)
        self.autostart_check = CheckBox("Автоматически запускать майнер при старте приложения")
        self.autostart_check.setChecked(self._settings.autostart_mining)
        layout.addWidget(self.autostart_check)
        self.notify_check = CheckBox("Показывать уведомление при получении бонуса")
        self.notify_check.setChecked(self._settings.notify_on_claim)
        layout.addWidget(self.notify_check)
        self.avatars_check = CheckBox("Показывать аватарки аккаунтов и каналов")
        self.avatars_check.setChecked(self._settings.show_avatars)
        self.avatars_check.setToolTip(
            "Загружать аватарки профилей Twitch: у аккаунтов в боковой панели "
            "и у каналов слева от ника и логина."
        )
        layout.addWidget(self.avatars_check)
        self.mentions_check = CheckBox("Следить за упоминаниями в чате (@ваш_логин)")
        self.mentions_check.setChecked(self._settings.chat_mentions)
        self.mentions_check.setToolTip(
            "Отдельное анонимное подключение к чату: покажет, кто, где и когда вас упомянул."
        )
        layout.addWidget(self.mentions_check)
        layout.addStretch(1)
        return page

    def _build_claim_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        form = _form()

        self.points_spin = SpinBox()
        self.points_spin.setRange(15, 3600)
        self.points_spin.setSuffix(" с")
        self.points_spin.setValue(int(self._settings.points_poll_seconds))
        form.addRow("Опрос live-каналов", self.points_spin)

        self.offline_spin = SpinBox()
        self.offline_spin.setRange(30, 86400)
        self.offline_spin.setSuffix(" с")
        self.offline_spin.setValue(int(self._settings.points_poll_offline_seconds))
        form.addRow("Опрос офлайн-каналов", self.offline_spin)

        self.status_spin = SpinBox()
        self.status_spin.setRange(30, 3600)
        self.status_spin.setSuffix(" с")
        self.status_spin.setValue(int(self._settings.status_poll_seconds))
        form.addRow("Проверка статусов", self.status_spin)
        layout.addLayout(form)
        self._divider(layout)

        layout.addWidget(QLabel("Повторные попытки при ошибке"))
        layout.addWidget(
            _hint(
                "Вместо общей паузы на 10 минут пауза действует только на канал и растёт "
                "экспоненциально. После нескольких неудач приложение само создаст новую "
                "веб-сессию (device id) и обновит Client-Version."
            )
        )
        form2 = _form()
        self.backoff_base_spin = DoubleSpinBox()
        self.backoff_base_spin.setRange(5.0, 600.0)
        self.backoff_base_spin.setDecimals(0)
        self.backoff_base_spin.setSuffix(" с")
        self.backoff_base_spin.setValue(self._settings.claim_backoff_base)
        form2.addRow("Первая пауза", self.backoff_base_spin)

        self.backoff_max_spin = DoubleSpinBox()
        self.backoff_max_spin.setRange(15.0, 3600.0)
        self.backoff_max_spin.setDecimals(0)
        self.backoff_max_spin.setSuffix(" с")
        self.backoff_max_spin.setValue(self._settings.claim_backoff_max)
        form2.addRow("Максимальная пауза", self.backoff_max_spin)

        self.rotate_after_spin = SpinBox()
        self.rotate_after_spin.setRange(0, 20)
        self.rotate_after_spin.setSpecialValueText("не менять")
        self.rotate_after_spin.setValue(self._settings.device_rotate_after_failures)
        form2.addRow("Device id после неудач", self.rotate_after_spin)

        self.rotate_cooldown_spin = DoubleSpinBox()
        self.rotate_cooldown_spin.setRange(1.0, 1440.0)
        self.rotate_cooldown_spin.setDecimals(0)
        self.rotate_cooldown_spin.setSuffix(" мин")
        self.rotate_cooldown_spin.setValue(self._settings.device_rotate_cooldown_minutes)
        form2.addRow("Не чаще, чем раз в", self.rotate_cooldown_spin)
        layout.addLayout(form2)
        layout.addStretch(1)
        return page

    def _build_predictions_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        layout.addWidget(
            _hint(
                "Автоучастие включается на вкладке «Действия». Здесь настраиваются "
                "стратегия, доля баланса и лимит ставки."
            )
        )

        form = _form()
        self.prediction_strategy_combo = ComboBox()
        for label, value in (
            ("Умная — за большинством", "smart"),
            ("Первый исход (синий)", "blue"),
            ("Второй исход (розовый)", "pink"),
            ("Наибольший коэффициент", "odds"),
        ):
            self.prediction_strategy_combo.addItem(label, value)
        index = max(0, self.prediction_strategy_combo.findData(self._settings.prediction_strategy))
        self.prediction_strategy_combo.setCurrentIndex(index)
        form.addRow("Стратегия", self.prediction_strategy_combo)

        self.prediction_percent_spin = SpinBox()
        self.prediction_percent_spin.setRange(1, 25)
        self.prediction_percent_spin.setSuffix(" %")
        self.prediction_percent_spin.setValue(self._settings.prediction_percent)
        form.addRow("Доля баланса", self.prediction_percent_spin)

        self.prediction_max_spin = SpinBox()
        self.prediction_max_spin.setRange(100, 5_000_000)
        self.prediction_max_spin.setSingleStep(100)
        self.prediction_max_spin.setSuffix(" баллов")
        self.prediction_max_spin.setValue(self._settings.prediction_max_points)
        form.addRow("Максимум за ставку", self.prediction_max_spin)
        layout.addLayout(form)

        layout.addWidget(
            _hint(
                "Ставка не делается, если на канале меньше 10 баллов. Опросы каналов "
                "не начисляют баллы, поэтому в автоучастие не входят."
            )
        )
        layout.addStretch(1)
        return page

    def _build_network_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        form = _form()

        client_row = QHBoxLayout()
        self.client_id_edit = QLineEdit(self._settings.client_id)
        client_row.addWidget(self.client_id_edit, 1)
        reset_client = make_button("Сбросить", variant="ghost")
        reset_client.clicked.connect(
            lambda: self.client_id_edit.setText("kimne78kx3ncx6brgo4mv6wki5h1ko")
        )
        client_row.addWidget(reset_client)
        wrap = QWidget()
        wrap.setLayout(client_row)
        client_row.setContentsMargins(0, 0, 0, 0)
        form.addRow("Client-Id", wrap)

        self.client_version_edit = QLineEdit(self._settings.client_version)
        self.client_version_edit.setPlaceholderText("авто — с главной страницы twitch.tv")
        form.addRow("Client-Version", self.client_version_edit)

        self.topics_spin = SpinBox()
        self.topics_spin.setRange(5, 50)
        self.topics_spin.setValue(self._settings.max_topics_per_connection)
        form.addRow("Тем PubSub на соединение", self.topics_spin)

        self.language_combo = ComboBox()
        languages = [
            ("en", "English"),
            ("ru", "Русский"),
            ("de", "Deutsch"),
            ("es", "Español"),
            ("fr", "Français"),
            ("it", "Italiano"),
            ("pl", "Polski"),
            ("pt", "Português"),
            ("tr", "Türkçe"),
            ("ko", "한국어"),
            ("ja", "日本語"),
        ]
        for code, label in languages:
            self.language_combo.addItem(label, code)
        index = max(0, self.language_combo.findData(self._settings.language))
        self.language_combo.setCurrentIndex(index)
        form.addRow("Язык телеметрии", self.language_combo)
        layout.addLayout(form)
        layout.addWidget(
            _hint(
                "Прокси задаётся в аккаунте и используется для всех его каналов. "
                "Поддерживаются HTTP, HTTPS и SOCKS5. Изменение Client-Version обычно не требуется."
            )
        )
        layout.addStretch(1)
        return page

    def _build_logs_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        form = _form()
        self.log_level_combo = ComboBox()
        for level in ("DEBUG", "INFO", "WARNING", "ERROR"):
            self.log_level_combo.addItem(level, level)
        self.log_level_combo.setCurrentIndex(max(0, self.log_level_combo.findData(self._settings.log_level)))
        form.addRow("Уровень журнала", self.log_level_combo)

        self.keep_logs_spin = SpinBox()
        self.keep_logs_spin.setRange(200, 50000)
        self.keep_logs_spin.setSingleStep(100)
        self.keep_logs_spin.setValue(self._settings.keep_logs)
        form.addRow("Строк в окне журнала", self.keep_logs_spin)
        layout.addLayout(form)

        row = QHBoxLayout()
        logs_button = make_button("Открыть папку логов", icon_name="folder", variant="ghost")
        logs_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.logs_dir())))
        )
        data_button = make_button("Открыть папку данных", icon_name="folder", variant="ghost")
        data_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.data_dir())))
        )
        row.addWidget(logs_button)
        row.addWidget(data_button)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(_hint(f"Конфигурация: {paths.config_path()}"))
        layout.addStretch(1)
        return page

    def _build_about_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)
        title = QLabel(f"T-Miner {__version__}")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)
        description = QLabel(
            "Мультиаккаунтный майнер канальных баллов Twitch с современным интерфейсом: "
            "бонусы, прогнозы, рейды, Twitch Drops, симуляция просмотра, прокси для каждого аккаунта "
            "и трёхуровневые настройки действий."
        )
        description.setWordWrap(True)
        layout.addWidget(description)
        note = QLabel(
            "Twitch не документирует внутренние API. Автоматизация просмотра и начисления "
            "баллов может нарушать условия использования Twitch — используйте на свой страх "
            "и риск, лучше на аккаунте, который не жалко потерять. OAuth-токен даёт полный "
            "доступ к аккаунту: не передавайте его третьим лицам."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {DIM}; line-height: 140%;")
        layout.addWidget(note)
        layout.addStretch(1)
        return page

    @staticmethod
    def _divider(layout: QVBoxLayout) -> None:
        line = QFrame()
        line.setObjectName("Divider")
        line.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(line)

    # --- сохранение --------------------------------------------------------

    def accept(self) -> None:
        base = self.backoff_base_spin.value()
        maximum = self.backoff_max_spin.value()
        if maximum < base:
            QMessageBox.warning(
                self,
                "Проверьте настройки",
                "Максимальная пауза не может быть меньше первой паузы.",
            )
            return
        data = self._settings.to_dict()
        data.update(
            {
                "claim_bonuses": self.claim_bonuses_check.isChecked(),
                "watch_simulation": self.watch_check.isChecked(),
                "auto_predictions": self.predictions_check.isChecked(),
                "auto_raids": self.raids_check.isChecked(),
                "auto_drops": self.drops_check.isChecked(),
                "watch_slots": self.slots_spin.value(),
                "watch_rotate_minutes": self.rotate_spin.value(),
                "points_poll_seconds": float(self.points_spin.value()),
                "points_poll_offline_seconds": float(self.offline_spin.value()),
                "status_poll_seconds": float(self.status_spin.value()),
                "claim_backoff_base": base,
                "claim_backoff_max": maximum,
                "device_rotate_after_failures": self.rotate_after_spin.value(),
                "device_rotate_cooldown_minutes": self.rotate_cooldown_spin.value(),
                "prediction_strategy": self.prediction_strategy_combo.currentData(),
                "prediction_percent": self.prediction_percent_spin.value(),
                "prediction_max_points": self.prediction_max_spin.value(),
                "chat_mentions": self.mentions_check.isChecked(),
                "client_id": self.client_id_edit.text().strip(),
                "client_version": self.client_version_edit.text().strip(),
                "max_topics_per_connection": self.topics_spin.value(),
                "language": self.language_combo.currentData(),
                "log_level": self.log_level_combo.currentData(),
                "keep_logs": self.keep_logs_spin.value(),
                "minimize_to_tray": self.tray_check.isChecked(),
                "start_minimized": self.start_min_check.isChecked(),
                "autostart_mining": self.autostart_check.isChecked(),
                "notify_on_claim": self.notify_check.isChecked(),
                "show_avatars": self.avatars_check.isChecked(),
            }
        )
        self.result_settings = AppSettings.from_dict(data)
        super().accept()


__all__ = [
    "AccountDialog",
    "BulkChannelsDialog",
    "ChannelDialog",
    "SettingsDialog",
    "TokenCheckThread",
]
