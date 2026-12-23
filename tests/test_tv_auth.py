from __future__ import annotations

import pytest

from miner.constants import TV_CLIENT_ID
from miner.models import AccountConfig
from miner.tv_auth import DeviceAuthError, parse_device_code


def test_parse_device_code() -> None:
    code = parse_device_code(
        {
            "device_code": "dev-123",
            "user_code": "ABCDEFGH",
            "verification_uri": "https://www.twitch.tv/activate",
            "expires_in": 1800,
            "interval": 5,
        }
    )
    assert code.device_code == "dev-123"
    assert code.user_code == "ABCDEFGH"
    assert code.verification_uri == "https://www.twitch.tv/activate"
    assert code.expires_in == 1800
    assert code.interval == 5


def test_parse_device_code_defaults_and_errors() -> None:
    code = parse_device_code({"device_code": "d", "user_code": "u"})
    assert code.verification_uri == "https://www.twitch.tv/activate"
    assert code.expires_in == 1800
    with pytest.raises(DeviceAuthError):
        parse_device_code({"device_code": "d"})
    with pytest.raises(DeviceAuthError):
        parse_device_code("not a dict")


def test_account_effective_client_id() -> None:
    web = AccountConfig(id="a", name="A", token="t")
    assert web.auth_type == "web"
    assert web.effective_client_id("web-client") == "web-client"
    tv = AccountConfig(id="b", name="B", token="t", auth_type="tv")
    assert tv.effective_client_id("web-client") == TV_CLIENT_ID
