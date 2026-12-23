from __future__ import annotations

import time

import pytest

from miner.history import (
    HistoryStore,
    aggregate_channel,
    latest_session_start,
    load_records,
    reason_label,
)


@pytest.fixture()
def store(tmp_path, monkeypatch) -> HistoryStore:
    monkeypatch.setattr("miner.history.history_dir", lambda: tmp_path / "history")
    return HistoryStore("acc", session_start=1000.0)


def test_history_roundtrip_and_aggregation(store: HistoryStore) -> None:
    store.begin_session(1000.0)
    store.points("xqc", 50, "WATCH")
    store.points("xqc", 250, "RAID")
    store.claim("xqc", 60)
    store.raid("xqc", "target")
    store.prediction_bet("xqc", "e1", 50, "Who?", "Blue")
    store.prediction_result("xqc", "e1", 120, "WIN", "Who?")
    store.prediction_bet("xqc", "e2", 20, "Again", "Pink")
    store.prediction_result("xqc", "e2", 0, "LOSE", "Again")
    store.points("other", 10, "WATCH")

    records = load_records("acc")
    stats = aggregate_channel(records, "xqc", 0)
    assert stats["points_total"] == 300
    assert stats["points_by_reason"] == {"WATCH": 50, "RAID": 250}
    assert stats["points_events"] == 2
    assert stats["claims"] == 1
    assert stats["claim_points"] == 60
    assert stats["raids"] == 1
    assert stats["predictions"] == 2
    assert stats["bets"] == 2
    assert stats["bet_stake"] == 70
    assert stats["wins"] == 1
    assert stats["losses"] == 1
    assert stats["prediction_points"] == 120
    assert latest_session_start(records) == pytest.approx(1000.0)


def test_aggregate_window_filters_old_records(store: HistoryStore) -> None:
    store.points("xqc", 100, "WATCH")
    records = load_records("acc")
    now = time.time()
    assert aggregate_channel(records, "xqc", now - 3600)["points_total"] == 100
    assert aggregate_channel(records, "xqc", now + 10)["points_total"] == 0


def test_missing_history_returns_empty(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("miner.history.history_dir", lambda: tmp_path / "history")
    assert load_records("nobody") == []
    assert aggregate_channel([], "xqc", 0)["bets"] == 0


def test_reason_labels() -> None:
    assert reason_label("WATCH") == "Просмотр"
    assert reason_label("raid") == "Рейды"
    assert reason_label("?") == "Другое"
    assert reason_label("SOMETHING_NEW") == "Something_New"
