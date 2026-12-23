from __future__ import annotations

import base64
import gzip
import json

from miner.spade import SpadeContext, WatchSession, encode_spade_events, iso_utc


def _ctx() -> SpadeContext:
    return SpadeContext(
        user_id="123",
        user_login="me",
        channel_login="chan",
        channel_id="456",
        broadcast_id="789",
        device_id="d" * 32,
        app_session_id="a" * 16,
        page_session_id="p" * 16,
        tab_session_id="t" * 16,
        benchmark_session_id="b" * 16,
        benchmark_server_id="s" * 32,
        localstorage_device_id="d" * 16,
        client_version="f707005d-c228-4548-ac0e-583b829122fa",
        game_id="509658",
        game_name="Just Chatting",
    )


def test_encode_spade_events_roundtrip() -> None:
    events = [{"event": "video-play", "properties": {"a": 1}}]
    blob = encode_spade_events(events)
    raw = gzip.decompress(base64.b64decode(blob)).decode("utf-8")
    assert json.loads(raw) == events


def test_watch_session_events() -> None:
    session = WatchSession(_ctx(), first_offset_seconds=30.0)
    play = session.video_play_event()
    minute = session.minute_watched_event(2)
    assert play["event"] == "video-play"
    assert minute["event"] == "minute-watched"
    assert play["properties"]["channel"] == "chan"
    assert play["properties"]["user_id"] == 123
    assert minute["properties"]["minutes_logged"] == 2
    assert minute["properties"]["game"] == "Just Chatting"


def test_iso_utc_shape() -> None:
    value = iso_utc(0)
    assert value.startswith("1970-01-01T00:00:00.")
    assert value.endswith("Z")
