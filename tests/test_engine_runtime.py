from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import pytest

from miner.engine import AccountRuntime, ChannelRuntime
from miner.gql import (
    ChannelInfo,
    ClaimOutcome,
    DropClaimOutcome,
    DropReward,
    IntegrityChallengeError,
    PointsInfo,
    RaidOutcome,
    TwitchError,
)
from miner.history import load_records
from miner.models import AccountConfig, AppSettings, ChannelConfig


class FakeClient:
    client_version = "test-version"

    def __init__(
        self,
        *,
        fail_claim: bool = False,
        claim_id: str | None = "claim-1",
        subscribed: bool | None = None,
        followed_logins: set[str] | None = None,
        drops_available: bool = False,
        drop_rewards: list[DropReward] | None = None,
    ) -> None:
        self.fail_claim = fail_claim
        self.claim_id = claim_id
        self.subscribed = subscribed
        self.followed_logins = followed_logins
        self.drops_available = drops_available
        self.drop_rewards = list(drop_rewards or [])
        self.claims: list[tuple[str, str]] = []
        self.raids: list[str] = []
        self.spade: list[list[dict]] = []
        self.claimed_drops: list[str] = []
        self._ids: dict[str, str] = {}

    def _channel_id(self, login: str) -> str:
        if login not in self._ids:
            self._ids[login] = str(1001 + len(self._ids))
        return self._ids[login]

    async def fetch_current_user(self):
        return {
            "id": "42",
            "login": "tester",
            "display_name": "Tester",
            "avatar_url": "https://cdn.example/account.png",
        }

    async def fetch_channels(self, logins):
        return {
            login: ChannelInfo(
                login=login,
                user_id=self._channel_id(login),
                display_name=login.title(),
                live=True,
                stream_id=f"stream-{login}",
                viewers=123,
                game_id="509658",
                game_name="Just Chatting",
                avatar_url=f"https://cdn.example/{login}.png",
            )
            for login in logins
        }

    async def fetch_community_points(self, channel_id):
        return PointsInfo(
            channel_id=channel_id,
            channel_login="chan",
            balance=100,
            available_claim_id=self.claim_id,
            available=True,
            subscribed=self.subscribed,
        )

    async def fetch_followed_logins(self):
        return None if self.followed_logins is None else set(self.followed_logins)

    async def claim_channel_points(self, channel_id, claim_id):
        if self.fail_claim:
            raise IntegrityChallengeError("integrity", detail="test")
        self.claims.append((channel_id, claim_id))
        return ClaimOutcome(
            ok=True,
            claim_id=claim_id,
            points_earned_total=50,
            points_earned_baseline=40,
            current_points=150,
        )

    async def fetch_playback_token(self, login):
        return {"value": "token", "signature": "sig"}

    async def send_spade_events(self, events):
        self.spade.append(list(events))
        return 200

    async def join_raid(self, raid_id):
        self.raids.append(str(raid_id))
        return RaidOutcome(ok=True, raid_id=str(raid_id), joined_id=str(raid_id))

    async def fetch_channel_drops(self, channel_id):
        return self.drops_available

    async def fetch_drop_inventory(self):
        return list(self.drop_rewards)

    async def claim_drop(self, drop_instance_id):
        self.claimed_drops.append(str(drop_instance_id))
        return DropClaimOutcome(ok=True, status="ELIGIBLE_FOR_ALL")

    is_open = True
    http_session = object()

    async def close(self) -> None:
        pass


def _account(logins: list[str] | None = None) -> AccountConfig:
    return AccountConfig(
        id="acc-test",
        name="Test",
        token="token",
        channels=[ChannelConfig(login=login) for login in (logins or ["channel"])],
    )


def _prepare(
    monkeypatch,
    tmp_path: Path,
    client: FakeClient,
    *,
    logins: list[str] | None = None,
    settings: AppSettings | None = None,
) -> AccountRuntime:
    monkeypatch.setattr("miner.engine.states_dir", lambda: tmp_path)
    monkeypatch.setattr("miner.history.history_dir", lambda: tmp_path / "history")
    events: list[dict] = []
    account = AccountRuntime(
        _account(logins),
        settings or AppSettings(watch_rotate_minutes=10),
        events.append,
    )
    account._start_pubsub = lambda: None  # type: ignore[method-assign]

    async def fake_client_for(proxy: str):
        return client

    account.client_for = fake_client_for  # type: ignore[method-assign]
    return account


def test_manual_claim_reports_no_chest(monkeypatch, tmp_path, caplog) -> None:
    client = FakeClient(claim_id=None)
    account = _prepare(monkeypatch, tmp_path, client)

    async def run():
        await account._start()
        await asyncio.sleep(0.05)
        await account.force_claim("channel")
        await account._shutdown()

    with caplog.at_level(logging.INFO):
        asyncio.run(run())
    messages = [record.getMessage() for record in caplog.records]
    assert any("доступных бонусных сундуков сейчас нет" in message for message in messages)
    assert client.claims == []


def test_start_refreshes_and_claims(monkeypatch, tmp_path) -> None:
    client = FakeClient()
    account = _prepare(monkeypatch, tmp_path, client)

    async def run():
        await account._start()
        await asyncio.sleep(0.05)
        channel = account.channels["channel"]
        result = (channel.live, channel.balance, channel.watching)
        await account._shutdown()
        return result

    live, balance, watching = asyncio.run(run())
    assert live is True
    assert balance == 150
    assert watching is True
    assert account.stats["claims"] == 1
    assert client.claims == [("1001", "claim-1")]
    assert client.spade and client.spade[0][0]["event"] == "video-play"


def test_integrity_failure_uses_per_channel_backoff(monkeypatch, tmp_path) -> None:
    client = FakeClient(fail_claim=True)
    account = _prepare(monkeypatch, tmp_path, client)

    async def run():
        await account._start()
        await asyncio.sleep(0.05)
        channel = account.channels["channel"]
        result = (channel.claim_guard.failures, channel.claim_guard.retry_in(), channel.claim_error)
        await account._shutdown()
        return result

    failures, retry_in, claim_error = asyncio.run(run())
    assert failures == 1
    assert 0 < retry_in <= 30
    assert claim_error == "integrity"
    assert account.stats["claims"] == 0


def test_best_watch_candidate_sorts_by_priority(monkeypatch, tmp_path) -> None:
    account = _prepare(monkeypatch, tmp_path, FakeClient())
    account.channels = {}
    for login, priority in (("a", 0), ("b", 5), ("c", 3), ("d", 5)):
        ch = ChannelRuntime(ChannelConfig(login=login, priority=priority), account)
        ch.live = True
        ch.stream_id = f"stream-{login}"
        account.channels[login] = ch

    first = account._best_watch_candidate(set(), {}, 0.0)
    assert first is not None and first.login == "b"
    second = account._best_watch_candidate({"b"}, {}, 0.0)
    assert second is not None and second.login == "d"
    third = account._best_watch_candidate({"b", "d"}, {}, 0.0)
    assert third is not None and third.login == "c"


def test_watch_uses_two_slots_and_priority(monkeypatch, tmp_path) -> None:
    client = FakeClient()
    logins = ["low1", "mid", "top", "low2", "high", "low3"]
    account = _prepare(
        monkeypatch,
        tmp_path,
        client,
        logins=logins,
        settings=AppSettings(watch_rotate_minutes=10, watch_slots=2),
    )

    async def run():
        await account._start()
        for login, priority in {"top": 5, "high": 3, "mid": 1}.items():
            account.channels[login].config.priority = priority
        await asyncio.sleep(0.1)
        watching = {ch.login for ch in account.channels.values() if ch.watching}
        sessions = account.stats["watch_sessions"]
        await account._shutdown()
        return watching, sessions

    watching, sessions = asyncio.run(run())
    assert watching == {"top", "high"}
    assert sessions == 2
    assert account.watch_limit == 2


def test_two_live_channels_both_watched_with_two_slots(
    monkeypatch, tmp_path, caplog
) -> None:
    client = FakeClient()
    account = _prepare(
        monkeypatch,
        tmp_path,
        client,
        logins=["low", "high"],
        settings=AppSettings(watch_rotate_minutes=10, watch_slots=2),
    )
    account.config.channels[0].priority = 0
    account.config.channels[1].priority = 5

    async def run():
        await account._start()
        await asyncio.sleep(0.1)
        watching = {ch.login for ch in account.channels.values() if ch.watching}
        sessions = account.stats["watch_sessions"]
        await account._shutdown()
        return watching, sessions

    with caplog.at_level(logging.INFO):
        watching, sessions = asyncio.run(run())
    assert watching == {"low", "high"}
    assert sessions == 2
    messages = [record.getMessage() for record in caplog.records]
    assert not any("вытесняет" in message for message in messages)


def test_priority_channel_preempts_active_slot(monkeypatch, tmp_path) -> None:
    client = FakeClient()
    account = _prepare(
        monkeypatch,
        tmp_path,
        client,
        logins=["low", "high"],
        settings=AppSettings(watch_rotate_minutes=0, watch_slots=1),
    )

    async def run():
        await account._start()
        high = account.channels["high"]
        high.live = False
        high.stream_id = None
        await asyncio.sleep(0.05)
        first = {ch.login for ch in account.channels.values() if ch.watching}
        high.live = True
        high.stream_id = "stream-high-2"
        high.config.priority = 5
        account._watch_wake.set()
        await asyncio.sleep(0.05)
        second = {ch.login for ch in account.channels.values() if ch.watching}
        sessions = account.stats["watch_sessions"]
        await account._shutdown()
        return first, second, sessions

    first, second, sessions = asyncio.run(run())
    assert first == {"low"}
    assert second == {"high"}
    assert sessions == 2


def test_prediction_strategy_choice(monkeypatch, tmp_path) -> None:
    account = _prepare(
        monkeypatch,
        tmp_path,
        FakeClient(),
        settings=AppSettings(prediction_strategy="smart"),
    )
    outcomes = [
        {"id": "blue", "title": "A", "total_points": 100},
        {"id": "pink", "title": "B", "total_points": 400},
    ]
    assert account._choose_outcome(outcomes)["id"] == "pink"
    account.settings.prediction_strategy = "odds"
    assert account._choose_outcome(outcomes)["id"] == "blue"
    account.settings.prediction_strategy = "blue"
    assert account._choose_outcome(outcomes)["id"] == "blue"
    account.settings.prediction_strategy = "pink"
    assert account._choose_outcome(outcomes)["id"] == "pink"
    assert account._choose_outcome([]) is None


def test_prediction_event_is_tracked(monkeypatch, tmp_path) -> None:
    account = _prepare(
        monkeypatch,
        tmp_path,
        FakeClient(),
        settings=AppSettings(auto_predictions=True),
    )

    async def run():
        await account._start()
        account._handle_prediction_event(
            "event-created",
            {
                "event": {
                    "id": "event-1",
                    "status": "ACTIVE",
                    "title": "Кто победит?",
                    "prediction_window_seconds": 60,
                    "outcomes": [
                        {"id": "blue", "title": "A", "total_points": 10},
                        {"id": "pink", "title": "B", "total_points": 30},
                    ],
                }
            },
            "1001",
        )
        tracked = "event-1" in account._predictions
        scheduled = "event-1" in account._prediction_bets
        await account._shutdown()
        return tracked, scheduled

    tracked, scheduled = asyncio.run(run())
    assert tracked is True
    assert scheduled is True


def test_actions_resolve_channel_account_global(monkeypatch, tmp_path) -> None:
    account = _prepare(
        monkeypatch,
        tmp_path,
        FakeClient(),
        settings=AppSettings(
            claim_bonuses=True,
            watch_simulation=True,
            auto_predictions=True,
            auto_raids=True,
            auto_drops=True,
        ),
    )
    ch = ChannelRuntime(ChannelConfig(login="xqc"), account)
    assert (
        ch.claim_enabled,
        ch.watch_enabled,
        ch.predictions_enabled,
        ch.raids_enabled,
        ch.drops_enabled,
    ) == (
        True,
        True,
        True,
        True,
        True,
    )
    account.config.watch = False
    account.config.predictions = False
    assert ch.watch_enabled is False
    assert ch.predictions_enabled is False
    assert ch.claim_enabled is True
    ch.config.watch = True
    ch.config.claim = False
    assert ch.watch_enabled is True
    assert ch.claim_enabled is False
    account.config.watch = True
    account.config.claim = False
    assert ch.claim_enabled is False
    ch.config.claim = True
    assert ch.claim_enabled is True
    account.settings.auto_raids = False
    assert ch.raids_enabled is False
    ch.config.raids = True
    assert ch.raids_enabled is True
    account.settings.auto_drops = False
    assert ch.drops_enabled is False
    ch.config.drops = True
    assert ch.drops_enabled is True
    ch.drops_available = True
    assert ch.drops_active is True
    ch.config.enabled = False
    assert ch.drops_active is False


def test_raid_message_joins_once_and_points_counted(monkeypatch, tmp_path) -> None:
    client = FakeClient()
    account = _prepare(monkeypatch, tmp_path, client)

    async def run():
        await account._start()
        ch = account.channels["channel"]
        payload = {
            "type": "raid_update_v2",
            "raid": {
                "id": "raid-1",
                "target_login": "target",
                "source_display_name": "Source",
            },
        }
        account._on_pubsub_message("raid.1001", payload)
        await asyncio.sleep(0.05)
        account._on_pubsub_message("raid.1001", payload)
        await asyncio.sleep(0.05)
        account._handle_user_points_event(
            "points-earned",
            {
                "balance": {"channel_id": "1001", "balance": 750},
                "point_gain": {
                    "channel_id": "1001",
                    "total_points": 250,
                    "reason_code": "RAID",
                },
            },
        )
        result = (
            list(client.raids),
            account.stats["raids"],
            account.stats["raid_points"],
            ch.balance,
        )
        await account._shutdown()
        return result

    raids, raid_count, raid_points, balance = asyncio.run(run())
    assert raids == ["raid-1"]
    assert raid_count == 1
    assert raid_points == 250
    assert balance == 750


def test_raid_disabled_for_channel_is_skipped(monkeypatch, tmp_path) -> None:
    client = FakeClient()
    account = _prepare(monkeypatch, tmp_path, client)
    account.config.raids = False

    async def run():
        await account._start()
        payload = {
            "type": "raid_update_v2",
            "raid": {"id": "raid-2", "target_login": "target"},
        }
        account._on_pubsub_message("raid.1001", payload)
        await asyncio.sleep(0.05)
        await account._shutdown()
        return list(client.raids)

    assert asyncio.run(run()) == []


def test_watch_disabled_for_account_does_not_watch(monkeypatch, tmp_path) -> None:
    client = FakeClient()
    account = _prepare(
        monkeypatch,
        tmp_path,
        client,
        settings=AppSettings(watch_simulation=True, watch_rotate_minutes=10),
    )
    account.config.watch = False

    async def run():
        await account._start()
        await asyncio.sleep(0.1)
        watching = {ch.login for ch in account.channels.values() if ch.watching}
        sessions = account.stats["watch_sessions"]
        await account._shutdown()
        return watching, sessions

    watching, sessions = asyncio.run(run())
    assert watching == set()
    assert sessions == 0


def test_predictions_can_be_disabled_per_channel(monkeypatch, tmp_path) -> None:
    account = _prepare(
        monkeypatch,
        tmp_path,
        FakeClient(),
        settings=AppSettings(auto_predictions=True),
    )
    account.config.predictions = False

    async def run():
        await account._start()
        account._handle_prediction_event(
            "event-created",
            {
                "event": {
                    "id": "event-2",
                    "status": "ACTIVE",
                    "title": "Test",
                    "prediction_window_seconds": 60,
                    "outcomes": [{"id": "blue", "title": "A", "total_points": 10}],
                }
            },
            "1001",
        )
        blocked = ("event-2" in account._predictions, "event-2" in account._prediction_bets)
        account.channels["channel"].config.predictions = True
        account._handle_prediction_event(
            "event-created",
            {
                "event": {
                    "id": "event-2",
                    "status": "ACTIVE",
                    "title": "Test",
                    "prediction_window_seconds": 60,
                    "outcomes": [{"id": "blue", "title": "A", "total_points": 10}],
                }
            },
            "1001",
        )
        allowed = "event-2" in account._prediction_bets
        await account._shutdown()
        return blocked, allowed

    blocked, allowed = asyncio.run(run())
    assert blocked == (True, False)
    assert allowed is True


def test_pubsub_topics_respect_channel_actions(monkeypatch, tmp_path) -> None:
    client = FakeClient()
    created: list[list] = []

    class FakePubSubManager:
        def __init__(self, session, token, subscriptions, on_message, **kwargs) -> None:
            created.append(list(subscriptions))

        def start(self) -> None:
            pass

        async def stop(self) -> None:
            pass

    monkeypatch.setattr("miner.engine.PubSubManager", FakePubSubManager)
    account = _prepare(
        monkeypatch,
        tmp_path,
        client,
        logins=["alpha", "beta", "gamma"],
        settings=AppSettings(auto_predictions=True, auto_raids=True, auto_drops=True),
    )
    async def run():
        await account._start()
        account.channels["beta"].config.predictions = False
        account.channels["gamma"].config.raids = False
        account.channels["alpha"].config.raids = True
        account.clients[""] = client
        AccountRuntime._start_pubsub(account)
        account.config.drops = False
        AccountRuntime._start_pubsub(account)
        await account._shutdown()

    asyncio.run(run())
    assert len(created) >= 2
    topics = {sub.name: sub.auth for sub in created[0]}
    assert topics["user-drop-events.42"] is True
    assert "user-drop-events.42" not in {sub.name for sub in created[1]}
    alpha_id = client._ids["alpha"]
    beta_id = client._ids["beta"]
    gamma_id = client._ids["gamma"]
    assert topics["community-points-user-v1.42"] is True
    assert topics["predictions-user-v1.42"] is True
    assert f"video-playback-by-id.{alpha_id}" in topics
    assert f"predictions-channel-v1.{alpha_id}" in topics
    assert f"predictions-channel-v1.{beta_id}" not in topics
    assert f"raid.{alpha_id}" in topics
    assert f"raid.{beta_id}" in topics
    assert f"raid.{gamma_id}" not in topics


def test_runtime_marks_followed_and_subscribed(monkeypatch, tmp_path) -> None:
    client = FakeClient(subscribed=True, followed_logins={"channel"})
    account = _prepare(monkeypatch, tmp_path, client, logins=["channel", "other"])
    events: list[dict] = []
    original_emit = account._emit

    def capture(event: dict) -> None:
        events.append(event)
        original_emit(event)

    account._emit = capture  # type: ignore[method-assign]

    async def run():
        await account._start()
        await asyncio.sleep(0.1)
        await account._refresh_follows()
        await asyncio.sleep(0.02)
        await account._shutdown()

    asyncio.run(run())
    snapshots = [
        event
        for event in events
        if event.get("type") == "channel" and event.get("login") == "channel"
    ]
    assert snapshots
    last = snapshots[-1]
    assert last["followed"] is True
    assert last["subscribed"] is True
    assert last["avatar_url"] == "https://cdn.example/channel.png"
    other = [
        event
        for event in events
        if event.get("type") == "channel" and event.get("login") == "other"
    ]
    assert other and other[-1]["followed"] is False


def test_runtime_writes_history_for_points_and_claims(monkeypatch, tmp_path) -> None:
    client = FakeClient()
    account = _prepare(monkeypatch, tmp_path, client)

    async def run():
        await account._start()
        ch = account.channels["channel"]
        channel_id = ch.channel_id
        account._handle_user_points_event(
            "points-earned",
            {
                "balance": {"channel_id": channel_id, "balance": 500},
                "point_gain": {
                    "channel_id": channel_id,
                    "total_points": 123,
                    "reason_code": "WATCH",
                },
            },
        )
        await account._shutdown()
        return channel_id

    channel_id = asyncio.run(run())
    assert channel_id
    records = load_records("acc-test")
    points = [record for record in records if record.get("kind") == "points"]
    assert any(
        record["login"] == "channel"
        and record["amount"] == 123
        and record["reason"] == "WATCH"
        for record in points
    )
    assert any(
        record.get("kind") == "claim" and record.get("login") == "channel"
        for record in records
    )


def test_watch_candidates_prefer_drops_and_respect_channel_toggle(
    monkeypatch, tmp_path
) -> None:
    account = _prepare(
        monkeypatch,
        tmp_path,
        FakeClient(),
        settings=AppSettings(watch_simulation=False, auto_drops=True),
    )
    ch = ChannelRuntime(ChannelConfig(login="a"), account)
    ch.live = True
    ch.stream_id = "s-a"
    ch.drops_available = True
    account.channels = {"a": ch}
    assert ch.drops_active is True
    assert [c.login for c in account._watch_candidates()] == ["a"]

    other = ChannelRuntime(ChannelConfig(login="b"), account)
    other.live = True
    other.stream_id = "s-b"
    other.drops_available = True
    other.config.drops = False
    account.channels["b"] = other
    assert other.drops_active is False
    assert [c.login for c in account._watch_candidates()] == ["a"]
    assert account._watch_rank(ch) > account._watch_rank(other)


def test_drop_progress_and_claim_pubsub_events(monkeypatch, tmp_path, caplog) -> None:
    client = FakeClient(
        drops_available=True,
        drop_rewards=[
            DropReward(
                instance_id="inst-ready",
                drop_id="drop-ready",
                name="Ready Reward",
                campaign="Campaign",
                game="Game",
                current_minutes=60,
                required_minutes=60,
            )
        ],
    )
    account = _prepare(
        monkeypatch,
        tmp_path,
        client,
        logins=["channel"],
        settings=AppSettings(watch_simulation=False, auto_drops=True),
    )
    account.config.watch = False

    async def run():
        await account._start()
        for _ in range(100):
            if account.channels["channel"].watching:
                break
            await asyncio.sleep(0.01)
        ch = account.channels["channel"]
        watched_for_drops = ch.watching
        account._on_pubsub_message(
            "user-drop-events.42",
            {
                "type": "drop-progress",
                "data": {
                    "drop_id": "drop-next",
                    "current_progress_min": 5,
                    "required_progress_min": 60,
                },
            },
        )
        account._on_pubsub_message(
            "user-drop-events.42",
            {
                "type": "drop-claim",
                "data": {"drop_id": "drop-next", "drop_instance_id": "inst-next"},
            },
        )
        for _ in range(100):
            if "inst-next" in client.claimed_drops:
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.15)
        result = (
            watched_for_drops,
            list(client.claimed_drops),
            account.stats["watch_sessions"],
            ch.watching,
        )
        await account._shutdown()
        return result

    with caplog.at_level(logging.INFO):
        watched, claimed, sessions, still_watching = asyncio.run(run())
    messages = "\n".join(record.getMessage() for record in caplog.records)
    assert watched is True
    assert "inst-ready" in claimed
    assert "inst-next" in claimed
    assert sessions >= 2
    assert still_watching is True
    assert "прогресс 5/60 мин" in messages
    assert "получен дроп" in messages


def test_drop_events_ignored_when_channel_drops_disabled(monkeypatch, tmp_path) -> None:
    client = FakeClient(drops_available=True)
    account = _prepare(monkeypatch, tmp_path, client, logins=["channel"])
    ch = ChannelRuntime(ChannelConfig(login="channel"), account)
    ch.watching = True
    ch.config.drops = False
    account.channels = {"channel": ch}
    account.by_channel_id = {"1001": ch}

    account._on_pubsub_message(
        "user-drop-events.42",
        {
            "type": "drop-claim",
            "data": {"drop_id": "d", "drop_instance_id": "inst-x"},
        },
    )
    account._handle_drop_event("drop-claim", {"drop_instance_id": "inst-y"})
    assert account._drop_event_channel() is None
    assert client.claimed_drops == []


def test_run_retries_startup_after_network_error(monkeypatch, tmp_path, caplog) -> None:
    client = FakeClient()
    attempts = {"count": 0}
    original_fetch = client.fetch_current_user

    async def flaky_fetch_current_user():
        attempts["count"] += 1
        if attempts["count"] == 1:
            try:
                raise ConnectionResetError(
                    10054, "Удаленный компьютер отклонил это сетевое подключение"
                )
            except ConnectionResetError as exc:
                raise TwitchError(
                    "Сетевая ошибка при запросе к Twitch GQL: [WinError 10054] ..."
                ) from exc
        return await original_fetch()

    client.fetch_current_user = flaky_fetch_current_user  # type: ignore[method-assign]
    account = _prepare(monkeypatch, tmp_path, client)
    delays: list[float] = []
    original_sleep = account._sleep_or_stop

    async def fake_sleep(seconds: float) -> bool:
        # Пропускаем только первую паузу переподключения; остальные ожидания
        # (циклы статуса, follows и т. п.) идут как обычно и не крутят CPU.
        if seconds == 5.0 and not delays:
            delays.append(seconds)
            return False
        return await original_sleep(seconds)

    account._sleep_or_stop = fake_sleep  # type: ignore[method-assign]

    async def run():
        task = asyncio.create_task(account.run())
        for _ in range(200):
            if account.status == "running":
                break
            await asyncio.sleep(0.01)
        await account.stop()
        await asyncio.wait_for(task, timeout=3.0)

    with caplog.at_level(logging.INFO, logger="miner"):
        asyncio.run(run())

    assert attempts["count"] == 2
    assert delays == [5.0]
    assert account.stats["errors"] == 1
    assert "channel" in account.channels
    messages = [record.getMessage() for record in caplog.records]
    assert any(
        message == (
            "[ОШИБКА] Потеряно соединение с Twitch (соединение сброшено). "
            "Переподключение через 5 с…"
        )
        for message in messages
    )
    assert not any("Traceback" in message for message in messages)


def test_background_task_network_error_logged_as_clean_line(
    monkeypatch, tmp_path, caplog
) -> None:
    account = _prepare(monkeypatch, tmp_path, FakeClient())

    async def failing_task():
        try:
            raise ConnectionResetError(
                10054, "Удаленный компьютер отклонил это сетевое подключение"
            )
        except ConnectionResetError as exc:
            raise TwitchError(
                "Сетевая ошибка при запросе к Twitch GQL: [WinError 10054] ..."
            ) from exc

    async def run():
        account._spawn(failing_task(), "test-task")
        await asyncio.sleep(0.05)

    with caplog.at_level(logging.INFO, logger="miner"):
        asyncio.run(run())

    messages = [record.getMessage() for record in caplog.records]
    assert any(
        message == (
            "Фоновая задача test-task завершилась с ошибкой: "
            "потеряно соединение с Twitch (соединение сброшено)"
        )
        for message in messages
    )
    assert not any("Traceback" in message for message in messages)
