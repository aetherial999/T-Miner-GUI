from __future__ import annotations

import queue
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from gui.dialogs import (  # noqa: E402
    AccountDialog,
    ChannelDialog,
    ChannelStatsDialog,
    SettingsDialog,
)
from gui.main_window import MainWindow  # noqa: E402
from miner.models import AccountConfig, AppConfig, AppSettings, ChannelConfig  # noqa: E402


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance


def test_main_window_basic(app, monkeypatch) -> None:
    monkeypatch.setattr("gui.main_window.save_config", lambda *args, **kwargs: None)
    config = AppConfig(
        accounts=[
            AccountConfig(
                id="a1",
                name="Тест",
                token="token",
                channels=[ChannelConfig(login="foo"), ChannelConfig(login="bar")],
            )
        ]
    )
    window = MainWindow(config, queue.Queue())
    try:
        assert window.table_view.model.rowCount() == 2
        assert window.account_title.text() == "Тест"

        window._on_channel_event(
            {
                "type": "channel",
                "account_id": "a1",
                "login": "foo",
                "display_name": "Foo",
                "enabled": True,
                "live": True,
                "viewers": 1234,
                "game": "Just Chatting",
                "balance": 4321,
                "claim_available": True,
                "claim_retry_in": 0,
                "watching": False,
                "watch_minutes": 0,
            }
        )
        assert window.card_balance._value.text() == "4 321"
        rows = {row["login"]: row for row in window.table_view.model.rows()}
        assert rows["foo"]["live"] is True
        assert rows["foo"]["balance"] == 4321
        assert rows["foo"]["claim_enabled"] is True
        assert rows["foo"]["raids_enabled"] is True
        assert rows["foo"]["drops_enabled"] is True

        window._apply_channel_actions([("a1", "foo")], "raids", False)
        assert config.accounts[0].channels[0].raids is False
        updated = {row["login"]: row for row in window.table_view.model.rows()}
        assert updated["foo"]["raids_enabled"] is False
        assert updated["bar"]["raids_enabled"] is True

        window._apply_channel_actions([("a1", "foo")], "drops", False)
        assert config.accounts[0].channels[0].drops is False
        updated = {row["login"]: row for row in window.table_view.model.rows()}
        assert updated["foo"]["drops_enabled"] is False
        assert updated["bar"]["drops_enabled"] is True

        window._on_stats_event(
            {
                "type": "stats",
                "accounts": {"a1": {"status": "running", "raids": 2, "raid_points": 500}},
            }
        )
        assert window.card_raids._value.text() == "2"
        config.accounts[0].channels[0].raids = None
        config.accounts[0].channels[0].drops = None

        assert not hasattr(window, "claim_button")
        window._refresh_sidebar()
        row = window.sidebar._rows["a1"]
        assert row._dot.text() == ""
        assert row._led.indicator == "active"
        window._on_channel_event(
            {
                "type": "channel",
                "account_id": "a1",
                "login": "foo",
                "watching": True,
            }
        )
        window._refresh_sidebar()
        row = window.sidebar._rows["a1"]
        assert row._dot.text().startswith("▶ foo")
        assert "Сейчас смотрю" in row._dot.toolTip()
        assert row._led.indicator == "active"

        window._on_log_event(
            {"type": "log", "level": "INFO", "message": "тест журнала", "ts": 1000.0, "account_id": "a1"}
        )
        window._on_log_event(
            {"type": "log", "level": "INFO", "message": "система", "ts": 1001.0, "account_id": ""}
        )
        assert any("тест журнала" in entry[1] for entry in window._log_buffers["a1"])
        assert window.log_panel.current_key() == "a1"
        assert "тест журнала" in window.log_panel.view.toPlainText()
        assert "система" not in window.log_panel.view.toPlainText()

        window._on_mention_event(
            {
                "type": "mention",
                "account_id": "a1",
                "login": "friend",
                "display_name": "Friend",
                "channel": "foo",
                "message": "@Tester привет",
                "ts": 1002.0,
            }
        )
        assert len(window._mentions) == 1
        assert "1" in window.mentions_button.text()

        window.table_view.set_search("bar")
        assert window.table_view.proxy.rowCount() == 1
        window.table_view.set_search("")
        assert window.table_view.proxy.rowCount() == 2
        columns = [spec[0] for spec in window.table_view.model.COLUMNS]
        assert "proxy" not in columns
        assert columns == ["channel", "priority", "status", "balance", "watch", "actions"]
    finally:
        window._quitting = True
        window.close()


def test_dialogs_action_controls(app) -> None:
    settings = AppSettings(
        claim_bonuses=True,
        watch_simulation=True,
        auto_predictions=False,
        auto_raids=True,
        auto_drops=False,
    )
    account = AccountConfig(
        id="a2",
        name="Аккаунт",
        token="token",
        watch=False,
        predictions=True,
    )
    account_dialog = AccountDialog(None, account=account, settings=settings)
    try:
        editor = account_dialog.actions_editor
        values = editor.values()
        assert values["watch"] is False
        assert values["predictions"] is True
        assert values["claim"] is None
        assert editor.button("watch", "inherit").text() == "Как в общих"
        assert editor.button("watch", "off").isChecked() is True
        assert editor.button("claim", "inherit").isChecked() is True
        assert "как в общих" in editor._state_labels["claim"].text()
        assert "включено" in editor._state_labels["claim"].text()
        editor.button("raids", "off").click()
        assert editor.values()["raids"] is False
        assert editor.values()["drops"] is None
        editor.button("drops", "on").click()
        assert editor.values()["drops"] is True
        assert editor._state_labels["drops"].text() == "принудительно включено"
        # У каждого действия одинаковый набор из трёх сегментов.
        assert all(
            set(editor._buttons[action]) == {"inherit", "on", "off"}
            for action in editor._buttons
        )
    finally:
        account_dialog.close()

    channel = ChannelConfig(login="foo", claim=False, watch=None)
    channel_dialog = ChannelDialog(
        None, channel=channel, settings=settings, account=account
    )
    try:
        editor = channel_dialog.actions_editor
        values = editor.values()
        assert values["claim"] is False
        assert values["watch"] is None
        assert values["predictions"] is None
        assert editor.button("watch", "inherit").text() == "Как у аккаунта"
        assert "выключено" in editor._state_labels["watch"].text()
        assert "как у аккаунта" in editor._state_labels["watch"].text()
        assert editor.values()["drops"] is None
        assert "выключено" in editor._state_labels["drops"].text()
        assert len(editor._buttons) == 5
    finally:
        channel_dialog.close()

    settings_dialog = SettingsDialog(settings)
    try:
        assert settings_dialog.raids_check.isChecked() is True
        assert settings_dialog.predictions_check.isChecked() is False
        assert settings_dialog.claim_bonuses_check.isChecked() is True
        assert settings_dialog.watch_check.isChecked() is True
        assert settings_dialog.drops_check.isChecked() is False
        assert settings_dialog.avatars_check.isChecked() is True
        settings_dialog.drops_check.setChecked(True)
        settings_dialog.avatars_check.setChecked(False)
        settings_dialog.accept()
        assert settings_dialog.result_settings is not None
        assert settings_dialog.result_settings.auto_drops is True
        assert settings_dialog.result_settings.show_avatars is False
    finally:
        settings_dialog.close()


def test_account_dialog_header_uses_t_miner_logo(app) -> None:
    from PySide6.QtCore import Qt

    from gui.icons import logo_pixmap

    dialog = AccountDialog(None, settings=AppSettings())
    try:
        expected = logo_pixmap(42).scaled(
            42,
            42,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        assert dialog.header_badge.pixmap().toImage() == expected.toImage()
    finally:
        dialog.close()


def test_device_login_uses_separate_visible_dialog(app, monkeypatch) -> None:
    from gui.dialogs import DeviceLoginDialog

    dialog = DeviceLoginDialog(None, autostart=False)
    try:
        assert dialog.code_label.text() == "Получаю код…"
        assert dialog.copy_button.isEnabled() is False
        assert dialog.retry_button.isHidden() is True

        dialog._on_code("ABCD-1234", "https://www.twitch.tv/activate")
        assert dialog.code_label.text() == "ABCD-1234"
        assert dialog.copy_button.isEnabled() is True
        assert QApplication.clipboard().text() == "ABCD-1234"
        assert "буфер" in dialog.status_label.text()

        dialog._on_thread_status("Ожидаю подтверждения на twitch.tv/activate…")
        assert "буфер" in dialog.status_label.text()

        dialog._on_failed("нет сети")
        assert "Не удалось войти" in dialog.status_label.text()
        assert dialog.retry_button.isHidden() is False
        assert dialog.code_label.text() == "ABCD-1234"

        dialog._on_code("WXYZ-5678", "")
        dialog._on_token(
            "tv-token",
            {"login": "tester", "display_name": "Tester", "avatar_url": "https://cdn/a.png"},
        )
        assert dialog.result_token == "tv-token"
        assert dialog.result_user["login"] == "tester"
        assert dialog.result() == int(DeviceLoginDialog.DialogCode.Accepted)
    finally:
        dialog.close()

    # AccountDialog больше не держит блок с кодом внутри себя и открывает
    # отдельное окно; после подтверждения токен подставляется в форму.
    class FakeDeviceDialog:
        def __init__(self, parent=None, *, proxy="", device_id="", autostart=True):
            self.result_token = "fake-token"
            self.result_user = {
                "login": "tester",
                "display_name": "Tester",
                "avatar_url": "https://cdn/avatar.png",
            }

        def exec(self):
            return int(DeviceLoginDialog.DialogCode.Accepted)

    monkeypatch.setattr("gui.dialogs.DeviceLoginDialog", FakeDeviceDialog)
    account_dialog = AccountDialog(None, settings=AppSettings())
    try:
        assert not hasattr(account_dialog, "device_box")
        account_dialog._start_device_login()
        assert account_dialog.token_edit.text() == "fake-token"
        assert account_dialog._auth_type == "tv"
        assert account_dialog.name_edit.text() == "Tester"
        assert account_dialog._avatar_url == "https://cdn/avatar.png"
        assert "Вход выполнен" in account_dialog.check_status.text()
        assert "Вход через Twitch (код)" in account_dialog.auth_hint.text()
        assert account_dialog.device_button.isEnabled() is True
    finally:
        account_dialog.close()


def test_account_row_shows_active_channels(app) -> None:
    from gui.widgets import AccountRow

    row = AccountRow()
    row.update_view("Основной", "@user", "running", "◆ 100", ["xqc", "kaicenat"])
    assert "▶" in row._dot.text()
    assert "+1" in row._dot.text()
    assert "xqc" in row._dot.toolTip()
    assert row._led.indicator == "active"
    row.update_view("Основной", "@user", "offline", "")
    assert row._dot.text() == ""
    assert row._led.indicator == "idle"
    row.update_view("Основной", "@user", "offline", "", indicator="disabled")
    assert row._led.indicator == "disabled"
    assert "выключен" in row._led.toolTip().lower()
    row.update_view("Основной", "@user", "auth_error", "")
    assert row._led.indicator == "error"


def test_sidebar_indicator_states(app) -> None:
    from gui.sidebar import Sidebar

    accounts = [
        AccountConfig(id="on", name="On", token="t", enabled=True),
        AccountConfig(id="off", name="Off", token="t", enabled=False),
        AccountConfig(id="err", name="Err", token="t", enabled=True),
        AccountConfig(id="run", name="Run", token="t", enabled=True),
        AccountConfig(id="wait", name="Wait", token="t", enabled=True),
    ]
    statuses = {
        "err": {"status": "auth_error"},
        "run": {"status": "running"},
        "wait": {"status": "starting"},
    }
    sidebar = Sidebar()
    try:
        sidebar.refresh(accounts, statuses, {}, {}, None)
        assert sidebar._rows["on"]._led.indicator == "idle"
        assert sidebar._rows["off"]._led.indicator == "disabled"
        assert sidebar._rows["err"]._led.indicator == "error"
        assert sidebar._rows["run"]._led.indicator == "active"
        assert sidebar._rows["wait"]._led.indicator == "warning"
    finally:
        sidebar.close()


def test_channel_stats_dialog_windows(app, monkeypatch) -> None:
    now = time.time()
    session = now - 100.0
    records = [
        {"ts": now - 90, "session": session, "kind": "points", "login": "foo", "amount": 50, "reason": "WATCH"},
        {"ts": now - 80, "session": session, "kind": "points", "login": "foo", "amount": 250, "reason": "RAID"},
        {"ts": now - 70, "session": session, "kind": "claim", "login": "foo", "amount": 50},
        {"ts": now - 60, "session": session, "kind": "raid", "login": "foo"},
        {"ts": now - 50, "session": session, "kind": "prediction_bet", "login": "foo", "amount": 50, "event_id": "e1"},
        {"ts": now - 40, "session": session, "kind": "prediction_bet", "login": "foo", "amount": 20, "event_id": "e2"},
        {"ts": now - 30, "session": session, "kind": "prediction_result", "login": "foo", "amount": 100, "result": "WIN", "event_id": "e1"},
        {"ts": now - 20, "session": session, "kind": "prediction_result", "login": "foo", "amount": 0, "result": "LOSE", "event_id": "e2"},
        {"ts": now - 2 * 86400, "session": session, "kind": "points", "login": "foo", "amount": 999, "reason": "CLAIM"},
    ]
    monkeypatch.setattr("gui.dialogs.load_records", lambda account_id: records)
    accounts = [
        AccountConfig(id="a1", name="A", token="t", channels=[ChannelConfig(login="foo")])
    ]
    dialog = ChannelStatsDialog(
        accounts[0], accounts[0].channels[0], session_start=session, running=True
    )
    try:
        assert dialog.points_value.text() == "+300"
        assert dialog.card_bonus._value.text() == "1"
        assert dialog.card_raids._value.text() == "1"
        assert dialog.card_predictions._value.text() == "2"
        assert dialog.card_bets._value.text() == "2"
        assert "1 побед" in dialog.card_bets._hint.text()
        assert "1 поражений" in dialog.card_bets._hint.text()

        dialog.window_combo.setCurrentIndex(1)  # 24 часа
        assert dialog.points_value.text() == "+300"
        assert dialog.card_predictions._value.text() == "2"
        dialog.window_combo.setCurrentIndex(2)  # 7 дней
        assert dialog.points_value.text() == "+1 299"
        dialog.window_combo.setCurrentIndex(3)  # 30 дней
        assert dialog.points_value.text() == "+1 299"
        assert dialog.window_combo.currentText() == "30 дней"
    finally:
        dialog._timer.stop()
        dialog.close()


def test_priority_display_uses_single_star(app) -> None:
    from PySide6.QtCore import Qt

    from gui.widgets import ChannelTableModel

    model = ChannelTableModel()
    model.set_rows(
        [
            {"account_id": "a1", "login": "a", "display_name": "A", "priority": 5},
            {"account_id": "a1", "login": "b", "display_name": "B", "priority": 3},
            {"account_id": "a1", "login": "c", "display_name": "C", "priority": 0},
        ]
    )
    texts = [
        model.data(model.index(row, 1), Qt.ItemDataRole.DisplayRole) for row in range(3)
    ]
    assert texts == ["5 ★", "3 ★", "—"]


def test_channel_row_tooltip_and_status_icons(app) -> None:
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QFont, QImage, QPainter
    from PySide6.QtWidgets import QStyleOptionViewItem

    from gui.widgets import ChannelNameDelegate, ChannelTableModel

    model = ChannelTableModel()
    model.set_rows(
        [
            {
                "account_id": "a1",
                "login": "foo",
                "display_name": "Foo",
                "followed": True,
                "subscribed": True,
                "drops_available": True,
                "drops_enabled": True,
                "enabled": True,
            },
            {
                "account_id": "a1",
                "login": "bar",
                "display_name": "Bar",
                "followed": False,
                "subscribed": False,
                "drops_available": True,
                "drops_enabled": False,
                "enabled": True,
            },
        ]
    )
    tip = model.data(model.index(0, 0), Qt.ItemDataRole.ToolTipRole)
    assert "Отслеживается: да" in tip
    assert "Подписан: да" in tip
    assert "Twitch Drops: доступны" in tip
    tip_other = model.data(model.index(1, 0), Qt.ItemDataRole.ToolTipRole)
    assert "Отслеживается: нет" in tip_other
    assert "Twitch Drops: доступны (действие «Дропсы» выключено)" in tip_other

    delegate = ChannelNameDelegate()
    for row in range(2):
        option = QStyleOptionViewItem()
        option.rect = QRect(0, 0, 320, 48)
        option.font = QFont("Segoe UI", 10)
        image = QImage(320, 48, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        delegate.paint(painter, option, model.index(row, 0))
        painter.end()
        assert not image.isNull()


def test_channel_context_menu_has_stats(app, monkeypatch) -> None:
    monkeypatch.setattr("gui.main_window.save_config", lambda *args, **kwargs: None)
    config = AppConfig(
        accounts=[
            AccountConfig(
                id="a1",
                name="Тест",
                token="token",
                channels=[ChannelConfig(login="foo")],
            )
        ]
    )
    window = MainWindow(config, queue.Queue())
    try:
        assert hasattr(window.table_view, "statsRequested")
        assert hasattr(window, "_show_channel_stats")
    finally:
        window._quitting = True
        window.close()


def test_avatars_toggle_and_rendering(app) -> None:
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter
    from PySide6.QtWidgets import QStyleOptionViewItem

    from gui.avatars import avatar_store
    from gui.widgets import AccountRow, ChannelNameDelegate, ChannelTableModel

    store = avatar_store()
    url = "https://cdn.example/test-avatar.png"
    source = QImage(64, 64, QImage.Format.Format_ARGB32)
    source.fill(QColor("#ff5500"))
    store.store_image(url, source)

    row = AccountRow()
    try:
        row.update_view(
            "Тест", "@user", "running", "", [], avatar_url=url, show_avatar=True
        )
        assert row._avatar_wrap.width() == 38
        assert row._avatar.isHidden() is False
        assert not row._avatar.pixmap().isNull()

        row.update_view(
            "Тест", "@user", "running", "", [], avatar_url=url, show_avatar=False
        )
        assert row._avatar_wrap.width() == 18
        assert row._avatar.isHidden() is True
        assert row._led.x() == 0

        row.update_view(
            "Тест", "@user", "running", "", [], avatar_url=url, show_avatar=True
        )
        assert row._avatar_wrap.width() == 38
        assert row._avatar.isHidden() is False
    finally:
        row.close()

    model = ChannelTableModel()
    model.set_rows(
        [
            {
                "account_id": "a1",
                "login": "foo",
                "display_name": "Foo",
                "game": "Just Chatting",
                "enabled": True,
                "avatar_url": url,
                "show_avatars": True,
            },
            {
                "account_id": "a1",
                "login": "bar",
                "display_name": "Bar",
                "game": "Just Chatting",
                "enabled": True,
                "avatar_url": url,
                "show_avatars": False,
            },
        ]
    )
    delegate = ChannelNameDelegate()
    images: list[QImage] = []
    for row_index in range(2):
        option = QStyleOptionViewItem()
        option.rect = QRect(0, 0, 360, 48)
        option.font = QFont("Segoe UI", 10)
        image = QImage(360, 48, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        delegate.paint(painter, option, model.index(row_index, 0))
        painter.end()
        images.append(image)
    with_avatar = images[0].pixelColor(28, 24)
    without_avatar = images[1].pixelColor(28, 24)
    assert with_avatar.red() > 200 and with_avatar.green() < 130
    assert not (
        without_avatar.red() > 200 and without_avatar.green() < 130
    )

    # События движка без ссылки на аватарку не должны стирать сохранённую ссылку
    # и настройку показа.
    assert model.update_row(
        {"account_id": "a1", "login": "foo", "avatar_url": "", "live": True}
    )
    updated = model.row_at(model.index(0, 0))
    assert updated is not None
    assert updated["avatar_url"] == url
    assert updated["show_avatars"] is True
    assert model.update_row({"account_id": "a1", "login": "bar", "live": True})
    updated_bar = model.row_at(model.index(1, 0))
    assert updated_bar is not None
    assert updated_bar["avatar_url"] == url
    assert updated_bar["show_avatars"] is False


def test_status_icons_are_aligned_in_fixed_slots(app) -> None:
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QFont, QImage, QPainter
    from PySide6.QtWidgets import QStyleOptionViewItem

    from gui.widgets import ChannelNameDelegate, ChannelTableModel

    rows = [
        {"login": "a", "display_name": "A", "followed": True, "subscribed": True},
        {
            "login": "very_long_login_name",
            "display_name": "Very Long Streamer Display Name",
            "followed": True,
            "subscribed": False,
        },
        {"login": "b", "display_name": "B", "followed": False, "subscribed": True},
        {
            "login": "another_very_long_login",
            "display_name": "Another Very Long Streamer Name",
            "followed": False,
            "subscribed": False,
        },
    ]
    for row in rows:
        row.update({"account_id": "a1", "enabled": True, "game": "Just Chatting"})
    model = ChannelTableModel()
    model.set_rows(rows)
    delegate = ChannelNameDelegate()

    width, height = 400, 48
    images: list[QImage] = []
    for row_index in range(len(rows)):
        option = QStyleOptionViewItem()
        option.rect = QRect(0, 0, width, height)
        option.font = QFont("Segoe UI", 10)
        image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        delegate.paint(painter, option, model.index(row_index, 0))
        painter.end()
        images.append(image)

    # Слоты значков фиксированы у правого края колонки и не зависят от длины текста.
    right = width - 12
    heart_left = right - (14 * 2 + 5)
    star_left = heart_left + 14 + 5
    top = (height - 14) // 2

    def filled_pixels(image: QImage, left: int) -> int:
        count = 0
        for y in range(top, top + 14):
            for x in range(left, left + 14):
                if image.pixelColor(x, y).alpha() > 40:
                    count += 1
        return count

    hearts = [filled_pixels(image, heart_left) for image in images]
    stars = [filled_pixels(image, star_left) for image in images]
    assert hearts[0] > 10 and hearts[1] > 10
    assert hearts[0] == hearts[1]
    assert hearts[2] == 0 and hearts[3] == 0
    assert stars[0] > 10 and stars[2] > 10
    assert stars[0] == stars[2]
    assert stars[1] == 0 and stars[3] == 0


def test_channel_dialogs_have_no_proxy_fields(app) -> None:
    from gui.dialogs import BulkChannelsDialog

    account = AccountConfig(
        id="a1", name="A", token="t", proxy="http://127.0.0.1:8080"
    )
    channel = ChannelConfig(login="foo")
    channel_dialog = ChannelDialog(None, channel=channel, account=account)
    try:
        assert not hasattr(channel_dialog, "proxy_edit")
        channel_dialog.accept()
        assert channel_dialog.result_channel is not None
        assert not hasattr(channel_dialog.result_channel, "proxy")
    finally:
        channel_dialog.close()

    bulk_dialog = BulkChannelsDialog(None, account=account)
    try:
        assert not hasattr(bulk_dialog, "proxy_edit")
        bulk_dialog.channels_edit.setPlainText("xqc\nkaicenat")
        bulk_dialog.accept()
        assert [ch.login for ch in bulk_dialog.result_channels] == ["xqc", "kaicenat"]
        assert all(not hasattr(ch, "proxy") for ch in bulk_dialog.result_channels)
    finally:
        bulk_dialog.close()


def test_avatar_placeholder_fallback(app) -> None:
    from PySide6.QtGui import QPixmap

    from gui.avatars import avatar_pixmap, placeholder_pixmap

    fallback = avatar_pixmap("", "Twitch", 32)
    assert isinstance(fallback, QPixmap)
    assert not fallback.isNull()
    assert placeholder_pixmap("Twitch", 32).cacheKey() == placeholder_pixmap("Twitch", 32).cacheKey()
    assert not avatar_pixmap("ftp://invalid/avatar.png", "?", 38, rounded=True).isNull()
