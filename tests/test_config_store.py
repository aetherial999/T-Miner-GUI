from __future__ import annotations

import json

import pytest

from miner.config_store import ConfigError, export_config, load_config, save_config
from miner.models import AccountConfig, AppConfig, AppSettings, ChannelConfig


def _config() -> AppConfig:
    return AppConfig(
        accounts=[
            AccountConfig(
                id="acc1",
                name="Основной",
                token="super-secret-token",
                proxy="http://127.0.0.1:8080",
                channels=[ChannelConfig(login="xqc"), ChannelConfig(login="fps_shaka")],
            )
        ],
        settings=AppSettings(points_poll_seconds=30),
    )


def test_save_load_roundtrip(tmp_path) -> None:
    path = tmp_path / "config.json"
    save_config(_config(), path)
    raw = path.read_text(encoding="utf-8")
    assert "super-secret-token" not in raw
    loaded = load_config(path)
    assert loaded.accounts[0].token == "super-secret-token"
    assert loaded.accounts[0].name == "Основной"
    assert loaded.accounts[0].auth_type == "web"
    assert [ch.login for ch in loaded.accounts[0].channels] == ["xqc", "fps_shaka"]
    assert loaded.settings.points_poll_seconds == 30


def test_tv_auth_type_roundtrip_and_legacy_default(tmp_path) -> None:
    config = _config()
    config.accounts[0].auth_type = "tv"
    path = tmp_path / "config.json"
    save_config(config, path)
    loaded = load_config(path)
    assert loaded.accounts[0].auth_type == "tv"

    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["accounts"][0].pop("auth_type")
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps(raw), encoding="utf-8")
    assert load_config(legacy).accounts[0].auth_type == "web"


def test_channel_proxy_removed_and_account_proxy_kept(tmp_path) -> None:
    path = tmp_path / "legacy.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "accounts": [
                    {
                        "id": "acc1",
                        "name": "A",
                        "token": "",
                        "proxy": "socks5://127.0.0.1:1080",
                        "channels": [{"login": "xqc", "proxy": "http://127.0.0.1:8080"}],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    loaded = load_config(path)
    account = loaded.accounts[0]
    assert account.proxy == "socks5://127.0.0.1:1080"
    assert not hasattr(account.channels[0], "proxy")
    out = tmp_path / "out.json"
    save_config(loaded, out)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["accounts"][0]["proxy"] == "socks5://127.0.0.1:1080"
    assert "proxy" not in data["accounts"][0]["channels"][0]


def test_export_without_tokens(tmp_path) -> None:
    path = tmp_path / "export.json"
    export_config(_config(), path)
    raw = path.read_text(encoding="utf-8")
    assert "super-secret-token" not in raw
    data = json.loads(raw)
    assert data["accounts"][0]["token"] == ""


def test_legacy_watch_defaults_migrate_once(tmp_path) -> None:
    path = tmp_path / "old.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "settings": {"watch_slots": 4, "watch_rotate_minutes": 10},
                "accounts": [],
            }
        ),
        encoding="utf-8",
    )
    loaded = load_config(path)
    assert loaded.version == 4
    assert loaded.settings.watch_slots == 2
    assert loaded.settings.watch_rotate_minutes == 0.0
    assert loaded.settings.ui_language == "en"

    loaded.settings.watch_slots = 3
    loaded.settings.watch_rotate_minutes = 15.0
    save_config(loaded, path)
    again = load_config(path)
    assert again.settings.watch_slots == 3
    assert again.settings.watch_rotate_minutes == 15.0
    assert again.settings.ui_language == "en"


def test_ui_language_migrates_to_english_once_and_keeps_russian_choice(tmp_path) -> None:
    path = tmp_path / "v2.json"
    path.write_text(
        json.dumps(
            {
                "version": 2,
                "settings": {"ui_language": "ru"},
                "accounts": [],
            }
        ),
        encoding="utf-8",
    )
    loaded = load_config(path)
    assert loaded.version == 4
    assert loaded.settings.ui_language == "en"

    loaded.settings.ui_language = "ru"
    save_config(loaded, path)
    again = load_config(path)
    assert again.version == 4
    assert again.settings.ui_language == "ru"


def test_notify_on_claim_migrates_to_off_once(tmp_path) -> None:
    path = tmp_path / "v3.json"
    path.write_text(
        json.dumps(
            {
                "version": 3,
                "settings": {"notify_on_claim": True},
                "accounts": [],
            }
        ),
        encoding="utf-8",
    )
    loaded = load_config(path)
    assert loaded.version == 4
    assert loaded.settings.notify_on_claim is False

    loaded.settings.notify_on_claim = True
    save_config(loaded, path)
    again = load_config(path)
    assert again.settings.notify_on_claim is True


def test_broken_config_raises(tmp_path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)
    assert list(tmp_path.glob("config.broken-*.json"))


def test_missing_config_returns_empty(tmp_path) -> None:
    config = load_config(tmp_path / "missing.json")
    assert config.accounts == []


def test_actions_overrides_roundtrip(tmp_path) -> None:
    config = _config()
    account = config.accounts[0]
    account.claim = True
    account.watch = False
    account.predictions = None
    account.raids = True
    account.drops = False
    account.channels[0].claim = False
    account.channels[0].watch = None
    account.channels[0].predictions = True
    account.channels[0].raids = False
    account.channels[0].drops = True
    account.channels[0].avatar_url = "https://cdn.example/channel.png"
    account.avatar_url = "https://cdn.example/account.png"
    config.settings.auto_raids = False
    config.settings.auto_drops = False
    config.settings.show_avatars = False
    path = tmp_path / "actions.json"
    save_config(config, path)
    loaded = load_config(path)
    loaded_account = loaded.accounts[0]
    assert (loaded_account.claim, loaded_account.watch) == (True, False)
    assert loaded_account.predictions is None
    assert loaded_account.raids is True
    assert loaded_account.drops is False
    loaded_channel = loaded_account.channels[0]
    assert (loaded_channel.claim, loaded_channel.watch) == (False, None)
    assert (loaded_channel.predictions, loaded_channel.raids) == (True, False)
    assert loaded_channel.drops is True
    assert loaded_channel.avatar_url == "https://cdn.example/channel.png"
    assert loaded_account.avatar_url == "https://cdn.example/account.png"
    assert loaded.settings.auto_raids is False
    assert loaded.settings.auto_drops is False
    assert loaded.settings.show_avatars is False
