from __future__ import annotations

import pytest

from miner.models import (
    ACTIVE_ACTIONS,
    AccountConfig,
    AppSettings,
    ChannelConfig,
    ValidationError,
    display_proxy,
    normalize_login,
    normalize_proxy,
    normalize_token,
    parse_tri_state,
    resolve_action,
    split_logins,
)


def test_normalize_login() -> None:
    assert normalize_login("FPS_Shaka") == "fps_shaka"
    assert normalize_login("https://www.twitch.tv/xqc?foo=bar") == "xqc"
    assert normalize_login("@example") == "example"
    with pytest.raises(ValidationError):
        normalize_login("плохой логин")
    with pytest.raises(ValidationError):
        normalize_login("")


def test_split_logins() -> None:
    assert split_logins("alpha, beta\nhttps://twitch.tv/charlie  alpha") == [
        "alpha",
        "beta",
        "charlie",
    ]


def test_normalize_token() -> None:
    assert normalize_token("oauth:abc") == "abc"
    assert normalize_token("Bearer abc") == "abc"
    assert normalize_token(" 'abc' ") == "abc"


def test_normalize_proxy() -> None:
    assert normalize_proxy("127.0.0.1:8080") == "http://127.0.0.1:8080"
    assert normalize_proxy("socks5://user:pass@127.0.0.1:1080") == (
        "socks5://user:pass@127.0.0.1:1080"
    )
    assert normalize_proxy("") == ""
    with pytest.raises(ValidationError):
        normalize_proxy("ftp://127.0.0.1:21")
    with pytest.raises(ValidationError):
        normalize_proxy("127.0.0.1")
    with pytest.raises(ValidationError):
        normalize_proxy("http://:8080")


def test_display_proxy_masks_password() -> None:
    assert display_proxy("http://user:secret@example.com:8080") == "http://user:***@example.com:8080"
    assert display_proxy("") == "—"


def test_settings_clamped() -> None:
    settings = AppSettings.from_dict(
        {
            "points_poll_seconds": 1,
            "status_poll_seconds": 999999,
            "claim_backoff_base": 1000,
            "claim_backoff_max": 2,
            "max_topics_per_connection": 100,
            "log_level": "BROKEN",
        }
    )
    assert settings.points_poll_seconds == 15
    assert settings.status_poll_seconds == 3600
    assert settings.claim_backoff_base == 600
    assert settings.claim_backoff_max == 15
    assert settings.max_topics_per_connection == 50
    assert settings.log_level == "INFO"


def test_channel_config_roundtrip() -> None:
    # Старый конфиг мог содержать прокси канала — теперь он игнорируется:
    # прокси задаётся только на уровне аккаунта.
    channel = ChannelConfig.from_dict(
        {"login": "xqc", "enabled": False, "claim": True, "watch": False, "proxy": "127.0.0.1:9050"}
    )
    assert channel.login == "xqc"
    assert not hasattr(channel, "proxy")
    assert "proxy" not in channel.to_dict()
    assert channel.to_dict()["enabled"] is False
    account = AccountConfig(id="a1", name="A", token="t", proxy="http://127.0.0.1:8080")
    assert account.proxy == "http://127.0.0.1:8080"
    assert "proxy" not in channel.to_dict()


def test_channel_priority_clamped() -> None:
    assert ChannelConfig.from_dict({"login": "aaa", "priority": 9}).priority == 5
    assert ChannelConfig.from_dict({"login": "aaa", "priority": -3}).priority == 0
    assert ChannelConfig.from_dict({"login": "aaa", "priority": "oops"}).priority == 0
    channel = ChannelConfig(login="aaa", priority=3)
    assert ChannelConfig.from_dict(channel.to_dict()).priority == 3


def test_watch_slots_clamped() -> None:
    assert AppSettings.from_dict({"watch_slots": 0}).watch_slots == 1
    assert AppSettings.from_dict({"watch_slots": 9}).watch_slots == 4
    assert AppSettings.from_dict({}).watch_slots == 2
    assert AppSettings().watch_slots == 2
    assert AppSettings(watch_slots=3).to_dict()["watch_slots"] == 3
    # По умолчанию канал в слоте не меняется до конца эфира.
    assert AppSettings().watch_rotate_minutes == 0.0
    assert AppSettings.from_dict({}).watch_rotate_minutes == 0.0
    assert AppSettings.from_dict({"watch_rotate_minutes": 15}).watch_rotate_minutes == 15.0
    assert AppSettings(watch_rotate_minutes=0).to_dict()["watch_rotate_minutes"] == 0.0


def test_prediction_settings_clamped() -> None:
    settings = AppSettings.from_dict(
        {
            "auto_predictions": True,
            "prediction_strategy": "nonsense",
            "prediction_percent": 100,
            "prediction_max_points": 1,
        }
    )
    assert settings.auto_predictions is True
    assert settings.prediction_strategy == "smart"
    assert settings.prediction_percent == 25
    assert settings.prediction_max_points == 100
    assert AppSettings.from_dict({"prediction_strategy": "odds"}).prediction_strategy == "odds"
    assert AppSettings(chat_mentions=False).to_dict()["chat_mentions"] is False


def test_tri_state_parsing_and_defaults() -> None:
    assert parse_tri_state(None) is None
    assert parse_tri_state(True) is True
    assert parse_tri_state(False) is False
    assert parse_tri_state("inherit") is None
    assert parse_tri_state("on") is True
    assert parse_tri_state("off") is False
    assert parse_tri_state("nonsense") is None
    assert AppSettings().auto_raids is True
    assert AppSettings.from_dict({}).auto_raids is True
    assert AppSettings.from_dict({"auto_raids": False}).auto_raids is False
    assert AppSettings(auto_raids=False).to_dict()["auto_raids"] is False
    assert AppSettings().auto_drops is True
    assert AppSettings.from_dict({}).auto_drops is True
    assert AppSettings.from_dict({"auto_drops": False}).auto_drops is False
    assert AppSettings(auto_drops=False).to_dict()["auto_drops"] is False
    assert AppSettings().show_avatars is True
    assert AppSettings.from_dict({}).show_avatars is True
    assert AppSettings.from_dict({"show_avatars": False}).show_avatars is False
    assert AppSettings(show_avatars=False).to_dict()["show_avatars"] is False
    assert AppSettings().notify_on_claim is False
    assert AppSettings.from_dict({}).notify_on_claim is False
    assert AppSettings(notify_on_claim=True).to_dict()["notify_on_claim"] is True


def test_actions_resolve_channel_then_account_then_global() -> None:
    settings = AppSettings(
        claim_bonuses=True,
        watch_simulation=True,
        auto_predictions=False,
        auto_raids=True,
        auto_drops=True,
    )
    account = AccountConfig(
        id="a1",
        name="A",
        token="t",
        watch=False,
        predictions=True,
    )
    assert [resolve_action(None, account, settings, a) for a in ACTIVE_ACTIONS] == [
        True,
        False,
        True,
        True,
        True,
    ]
    channel = ChannelConfig(
        login="xqc",
        claim=False,
        watch=True,
        predictions=False,
        raids=None,
        drops=None,
    )
    assert [resolve_action(channel, account, settings, a) for a in ACTIVE_ACTIONS] == [
        False,
        True,
        False,
        True,
        True,
    ]
    settings.auto_raids = False
    assert resolve_action(channel, account, settings, "raids") is False
    settings.auto_drops = False
    assert resolve_action(channel, account, settings, "drops") is False
    channel.drops = True
    assert resolve_action(channel, account, settings, "drops") is True


def test_channel_actions_migrate_from_legacy_config() -> None:
    legacy = ChannelConfig.from_dict(
        {"login": "xqc", "enabled": True, "claim": False, "watch": True, "proxy": ""}
    )
    assert legacy.claim is False
    assert legacy.watch is None
    assert legacy.predictions is None
    assert legacy.raids is None
    assert legacy.drops is None

    modern = ChannelConfig.from_dict(legacy.to_dict())
    assert modern.claim is False
    assert modern.watch is None
    assert modern.predictions is None
    assert modern.raids is None
    assert modern.drops is None
    assert modern.avatar_url == ""
    assert legacy.to_dict()["actions_schema"] == 3


def test_avatar_urls_roundtrip_in_models() -> None:
    channel = ChannelConfig.from_dict(
        {"login": "xqc", "avatar_url": "https://cdn.example/xqc.png"}
    )
    assert channel.avatar_url == "https://cdn.example/xqc.png"
    assert channel.to_dict()["avatar_url"] == "https://cdn.example/xqc.png"
    account = AccountConfig(
        id="a1",
        name="A",
        token="t",
        avatar_url="https://cdn.example/account.png",
    )
    assert account.avatar_url == "https://cdn.example/account.png"
