from __future__ import annotations

import queue

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QTabWidget  # noqa: E402

from gui import i18n  # noqa: E402
from gui.dialogs import (  # noqa: E402
    TOKEN_HELP_HTML,
    AccountDialog,
    DeviceLoginDialog,
    SettingsDialog,
)
from gui.main_window import MainWindow  # noqa: E402
from miner.models import (  # noqa: E402
    AccountConfig,
    AppConfig,
    AppSettings,
    ChannelConfig,
)


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    i18n.install(instance)
    yield instance
    i18n.set_language("ru")


def test_ui_language_setting_roundtrip() -> None:
    assert AppSettings().ui_language == "en"
    assert AppSettings().to_dict()["ui_language"] == "en"
    assert AppSettings(ui_language="en").to_dict()["ui_language"] == "en"
    assert AppSettings.from_dict({"ui_language": "en"}).ui_language == "en"
    assert AppSettings.from_dict({"ui_language": "ru"}).ui_language == "ru"
    assert AppSettings.from_dict({"ui_language": "de"}).ui_language == "en"
    assert AppSettings.from_dict({}).ui_language == "en"


def test_english_translation_catalog_and_patterns(app) -> None:
    i18n.set_language("en")
    try:
        assert i18n.tr("Запустить") == "Start"
        assert i18n.tr("2 канала") == "2 channels"
        assert i18n.tr("1 канал") == "1 channel"
        assert i18n.tr("Аккаунт «Test» добавлен") == 'Account "Test" added'
        assert i18n.tr("включено · как в общих") == "enabled · global default"
        assert i18n.tr("выключено · как у аккаунта") == "disabled · account default"
        assert i18n.tr("В работе: 1 ч 02 мин") == "Running: 1 h 02 min"
        assert i18n.tr("Бонус получен: +50 очков на Name (@login), баланс 150") == (
            "Bonus claimed: +50 points on Name (@login), balance 150"
        )
        assert i18n.tr("ЖУРНАЛ · TEST") == "LOG · TEST"
        assert i18n.tr("Наследовать настройку более высокого уровня (сейчас: включено)") == (
            "Inherit the higher-level setting (now: enabled)"
        )
        assert i18n.tr("2 побед · 1 поражений") == "2 wins · 1 loss"
        # Пользовательские данные не переводятся.
        assert i18n.tr("Aetherial") == "Aetherial"
    finally:
        i18n.set_language("ru")
        assert i18n.tr("Запустить") == "Запустить"


def test_token_help_dialog_translated_to_english(app) -> None:
    i18n.set_language("en")
    try:
        translated = i18n.tr(TOKEN_HELP_HTML)
        assert translated.startswith("<b>Two sign-in methods</b>")
        assert "Two sign-in methods" in translated
        assert "twitch.tv/activate" in translated
        assert not any("\u0400" <= char <= "\u04ff" for char in translated)
        assert i18n.tr("Способы входа") == "Sign-in methods"
    finally:
        i18n.set_language("ru")
        assert i18n.tr(TOKEN_HELP_HTML) == TOKEN_HELP_HTML


def test_log_messages_translated_to_english(app) -> None:
    i18n.set_language("en")
    try:
        ready = i18n.tr_log(
            "Готово: каналов 4, в эфире 0. Прокси: без прокси. Действия: "
            "бонусы 4/4, просмотр 4/4, прогнозы 4/4, рейды 4/4, дропсы 4/4. "
            "Опрос=45 с, пауза при ошибке=20–180 с."
        )
        assert ready == (
            "Ready: channels 4, live 0. Proxy: no proxy. Actions: "
            "bonuses 4/4, watch 4/4, predictions 4/4, raids 4/4, drops 4/4. "
            "Poll=45 s, error pause=20–180 s."
        )
        assert i18n.tr_log(
            "[WATCH] Одновременных просмотров: 2 "
            "(приоритеты 0–5 действуют только при конкуренции за слоты)"
        ) == (
            "[WATCH] Simultaneous watches: 2 "
            "(priorities 0–5 apply only when live channels compete for slots)"
        )
        assert i18n.tr_log(
            "[WATCH] Нет live-каналов для симуляции просмотра; жду stream-up…"
        ) == "[WATCH] No live channels to simulate watching; waiting for stream-up…"
        assert i18n.tr_log("[POINTS] bratishkinoff: стартовый баланс 1061948") == (
            "[POINTS] bratishkinoff: starting balance 1061948"
        )
        assert i18n.tr_log(
            "[ОШИБКА] Потеряно соединение с Twitch (соединение сброшено). "
            "Переподключение через 5 с…"
        ) == (
            "[ERROR] Lost connection to Twitch (connection reset). "
            "Reconnecting in 5 s…"
        )
        assert i18n.tr_log(
            "[BONUS] xqc: получен бонус +50 очков (база: 50, множители: x1.2 (SUB)), "
            "баланс 1061998"
        ) == (
            "[BONUS] xqc: bonus claimed +50 points (base: 50, multipliers: x1.2 (SUB)), "
            "balance 1061998"
        )
        assert i18n.tr_log(
            "[DROPS] @xqc: получен дроп «Cool Drop» "
            "(кампания «My Campaign», Cool Game)"
        ) == (
            '[DROPS] @xqc: drop "Cool Drop" claimed '
            '(campaign "My Campaign", Cool Game)'
        )
        # Traceback не переводится, а пользовательский текст в чате остаётся как есть.
        traceback = "[ОШИБКА] Потеряно соединение с Twitch (соединение сброшено).\nTraceback: boom"
        translated = i18n.tr_log(traceback)
        assert translated.startswith("[ERROR] Lost connection to Twitch")
        assert translated.endswith("\nTraceback: boom")
        assert i18n.tr_log("[CHAT] @user упомянул(а) вас в #xqc: привет") == (
            "[CHAT] @user mentioned you in #xqc: привет"
        )
    finally:
        i18n.set_language("ru")
        assert i18n.tr_log("Подключаюсь к Twitch…") == "Подключаюсь к Twitch…"


def test_log_view_rerenders_on_language_switch(app) -> None:
    from gui.widgets import LogView

    i18n.set_language("ru")
    view = LogView()
    try:
        view.append_log(
            "INFO",
            "Готово: каналов 4, в эфире 0. Прокси: без прокси. Действия: "
            "бонусы 4/4, просмотр 4/4, прогнозы 4/4, рейды 4/4, дропсы 4/4. "
            "Опрос=45 с, пауза при ошибке=20–180 с.",
        )
        assert "Готово:" in view.toPlainText()
        i18n.set_language("en")
        view._render_all()
        text = view.toPlainText()
        assert "Ready: channels 4, live 0" in text
        assert "Actions: bonuses 4/4, watch 4/4, predictions 4/4, raids 4/4, drops 4/4" in text
        assert "Готово:" not in text
        i18n.set_language("ru")
        view._render_all()
        assert "Готово:" in view.toPlainText()
    finally:
        i18n.set_language("ru")
        view.close()


def test_channel_tooltip_translated_to_english(app) -> None:
    from gui.widgets import ChannelTableModel

    model = ChannelTableModel()
    row = {
        "login": "bratishkinoff",
        "display_name": "bratishkinoff",
        "enabled": True,
        "live": False,
        "priority": 5,
        "balance": 1061948,
        "followed": True,
        "subscribed": False,
        "drops_available": False,
        "drops_enabled": True,
    }
    i18n.set_language("en")
    try:
        tip = model._tooltip(row)
        assert "Actions: Bonuses: on, Watch: on, Predictions: on, Raids: on, Drops: on" in tip
        assert "Followed: yes" in tip
        assert "Subscribed: no" in tip
        assert "Twitch Drops: no" in tip
        assert not any("\u0400" <= char <= "\u04ff" for char in tip)

        row["drops_available"] = True
        row["drops_enabled"] = False
        tip = model._tooltip(row)
        assert "Twitch Drops: available (Drops action is disabled)" in tip
    finally:
        i18n.set_language("ru")


def test_main_window_language_toggle(app, monkeypatch) -> None:
    monkeypatch.setattr("gui.main_window.save_config", lambda *args, **kwargs: None)
    config = AppConfig(
        settings=AppSettings(ui_language="ru"),
        accounts=[
            AccountConfig(
                id="a1",
                name="Aetherial",
                token="token",
                auth_type="tv",
                channels=[ChannelConfig(login="foo"), ChannelConfig(login="bar")],
            )
        ],
    )
    window = MainWindow(config, queue.Queue())
    try:
        window.show()
        app.processEvents()
        assert window.start_button.text() == "Запустить"
        assert window.sidebar.add_button.text() == "Добавить аккаунт"
        assert window.language_switch._buttons["ru"].isChecked()
        assert window.language_switch._buttons["en"].isChecked() is False

        window._on_log_event(
            {
                "type": "log",
                "level": "INFO",
                "account_id": "a1",
                "ts": 100.0,
                "message": (
                    "Готово: каналов 2, в эфире 0. Прокси: без прокси. Действия: "
                    "бонусы 2/2, просмотр 2/2, прогнозы 2/2, рейды 2/2, дропсы 2/2. "
                    "Опрос=45 с, пауза при ошибке=20–180 с."
                ),
            }
        )
        assert "Готово: каналов 2" in window.log_panel.view.toPlainText()

        window._set_ui_language("en")
        app.processEvents()
        assert config.settings.ui_language == "en"
        assert window.start_button.text() == "Start"
        assert window.sidebar.add_button.text() == "Add account"
        assert window.account_subtitle.text() == "2 channels  ·  code sign-in"
        log_text = window.log_panel.view.toPlainText()
        assert "Ready: channels 2, live 0" in log_text
        assert "Actions: bonuses 2/2, watch 2/2, predictions 2/2, raids 2/2, drops 2/2" in log_text
        assert "Готово:" not in log_text
        assert window.table_view.model.headerData(0, Qt.Orientation.Horizontal) == "CHANNEL"
        titles = [label.text() for label in window.card_balance.findChildren(QLabel)]
        assert "BALANCE" in titles
        assert window.log_panel.title.text().startswith("LOG · ")
        assert window.language_switch._buttons["en"].isChecked()
        assert window.language_switch._buttons["ru"].isChecked() is False

        window._set_ui_language("ru")
        app.processEvents()
        assert config.settings.ui_language == "ru"
        assert window.start_button.text() == "Запустить"
        assert window.sidebar.add_button.text() == "Добавить аккаунт"
        assert window.account_subtitle.text() == "2 канала  ·  вход по коду"
        titles = [label.text() for label in window.card_balance.findChildren(QLabel)]
        assert "БАЛАНС" in titles
        assert window.log_panel.title.text().startswith("ЖУРНАЛ · ")
        assert "Готово: каналов 2" in window.log_panel.view.toPlainText()
        assert window.language_switch._buttons["ru"].isChecked()
    finally:
        i18n.set_language("ru")
        window.close()


def test_dialogs_translated_to_english(app) -> None:
    i18n.set_language("en")
    settings = AppSettings()
    account = AccountConfig(
        id="a1",
        name="Aetherial",
        token="token",
        auth_type="tv",
        channels=[ChannelConfig(login="foo")],
    )
    account_dialog = AccountDialog(None, account=account, settings=settings)
    try:
        account_dialog.show()
        app.processEvents()
        assert account_dialog.windowTitle() == "Edit account"
        editor = account_dialog.actions_editor
        assert editor.button("claim", "inherit").text() == "Global default"
        assert editor.button("claim", "on").text() == "On"
        assert editor.button("claim", "off").text() == "Off"
        assert editor._state_labels["claim"].text() == "enabled · global default"
        button_texts = [button.text() for button in account_dialog.findChildren(QPushButton)]
        assert "Save" in button_texts
        assert "Cancel" in button_texts
    finally:
        account_dialog.close()

    settings_dialog = SettingsDialog(settings)
    try:
        settings_dialog.show()
        app.processEvents()
        tabs = settings_dialog.findChild(QTabWidget)
        assert tabs is not None
        tab_texts = [tabs.tabText(index) for index in range(tabs.count())]
        assert "Actions" in tab_texts
        assert "General" in tab_texts
        assert "About" in tab_texts
        assert settings_dialog.windowTitle() == "Settings"
    finally:
        settings_dialog.close()

    device_dialog = DeviceLoginDialog(None, autostart=False)
    try:
        device_dialog.show()
        app.processEvents()
        assert device_dialog.windowTitle() == "Twitch sign-in"
        assert device_dialog.copy_button.text() == "Copy code"
        assert device_dialog.retry_button.text() == "Get a new code"
        assert device_dialog.cancel_button.text() == "Cancel"
    finally:
        device_dialog.close()
    i18n.set_language("ru")


def test_account_row_points_badge_and_elided_name(app) -> None:
    from gui.widgets import AccountRow

    row = AccountRow()
    row.resize(280, 68)
    row.update_view(
        "ОченьДлинныйНикАккаунта12345",
        "@long_login",
        "running",
        "◆ 1 574 689",
        [],
    )
    assert row._points._text.text() == "1 574 689"
    assert not row._points._icon.isHidden()
    assert row._name.full_text() == "ОченьДлинныйНикАккаунта12345"
    assert row._name.toolTip() == "ОченьДлинныйНикАккаунта12345"

    row.update_view("Test", "@test", "offline", "")
    assert row._points.isHidden()
    assert row._name.full_text() == "Test"
