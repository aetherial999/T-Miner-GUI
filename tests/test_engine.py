from __future__ import annotations

import queue

from miner.engine import ClaimGuard, MinerEngine
from miner.models import AppConfig, AppSettings


def test_claim_backoff_grows_and_is_capped(monkeypatch) -> None:
    monkeypatch.setattr("miner.engine.random.uniform", lambda a, b: 1.0)
    guard = ClaimGuard()
    settings = AppSettings(claim_backoff_base=20, claim_backoff_max=180)
    delays = [round(guard.fail(settings, "integrity")) for _ in range(6)]
    assert delays == [20, 40, 80, 160, 180, 180]
    assert guard.failures == 6
    guard.reset()
    assert guard.failures == 0
    assert guard.ready()


def test_engine_without_accounts_stops_with_error() -> None:
    events: queue.Queue = queue.Queue()
    engine = MinerEngine(AppConfig(), events.put)
    engine.start()
    engine.wait(5.0)
    assert not engine.is_running

    collected = []
    while True:
        try:
            collected.append(events.get_nowait())
        except queue.Empty:
            break
    states = [event.get("state") for event in collected if event.get("type") == "engine"]
    assert "error" in states
    assert "stopped" in states
