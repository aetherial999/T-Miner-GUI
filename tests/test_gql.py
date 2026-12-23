from __future__ import annotations

import asyncio
import json
from collections import deque

import pytest

from miner.gql import (
    CLAIM_DROP_HASH,
    CLAIM_POINTS_HASH,
    CHANNEL_FOLLOWS_HASH,
    DROP_CHANNEL_CAMPAIGNS_HASH,
    DROP_HIGHLIGHT_HASH,
    DROP_INVENTORY_HASH,
    JOIN_RAID_HASH,
    MAKE_PREDICTION_HASH,
    AuthError,
    ClientOptions,
    IntegrityChallengeError,
    RateLimitError,
    TwitchGQL,
)
from miner.constants import TV_CLIENT_ID
from miner.state import new_session_state


def _client() -> TwitchGQL:
    return TwitchGQL(ClientOptions(token="token"), new_session_state(), state_dir=None)


def _patch_async(client: TwitchGQL, name: str, func) -> None:
    setattr(client, name, func)


def test_gql_headers() -> None:
    client = _client()
    headers = client._gql_headers("integrity-token")
    assert headers["Authorization"] == "OAuth token"
    assert headers["Client-Integrity"] == "integrity-token"
    assert headers["Client-Id"]
    assert headers["Client-Version"]
    assert headers["X-Device-Id"] == client.state.device_id


def test_gql_headers_tv_client_without_integrity() -> None:
    client = _client()
    headers = client._gql_headers(None, client_id=TV_CLIENT_ID)
    assert headers["Client-Id"] == TV_CLIENT_ID
    assert "Client-Integrity" not in headers
    assert set(headers) == {
        "Client-Id",
        "Client-Version",
        "X-Device-Id",
        "Client-Session-Id",
        "User-Agent",
        "Authorization",
    }


def test_integrity_retry_recovers() -> None:
    client = _client()
    responses = deque(
        [
            (
                200,
                json.dumps(
                    {
                        "errors": [{"message": "challenge"}],
                        "extensions": {"challenge": {"type": "integrity"}},
                    }
                ),
            ),
            (
                200,
                json.dumps(
                    {
                        "errors": [
                            {"message": "failed", "extensions": {"code": "IntegrityCheckFailed"}}
                        ]
                    }
                ),
            ),
            (200, json.dumps({"data": {"ok": True}})),
        ]
    )
    token_calls: list[bool] = []

    async def fake_post(payload, headers):
        return responses.popleft()

    async def fake_token(force: bool = False):
        token_calls.append(force)
        client._integrity_token = "itok"
        client._integrity_refresh_at = 9e18
        return "itok"

    async def fake_version(force: bool = False):
        return client.client_version

    _patch_async(client, "_post_gql", fake_post)
    _patch_async(client, "get_integrity_token", fake_token)
    _patch_async(client, "_resolve_client_version", fake_version)

    result = asyncio.run(client._raw_gql({"query": "x"}, require_integrity=True))
    assert result == {"data": {"ok": True}}
    assert len(token_calls) == 3
    assert token_calls[-1] is True


def test_integrity_failure_raises() -> None:
    client = _client()
    response = (
        200,
        json.dumps(
            {"errors": [{"message": "nope"}], "extensions": {"challenge": {"type": "integrity"}}}
        ),
    )

    async def fake_post(payload, headers):
        return response

    async def fake_token(force: bool = False):
        return "itok"

    async def fake_version(force: bool = False):
        return client.client_version

    _patch_async(client, "_post_gql", fake_post)
    _patch_async(client, "get_integrity_token", fake_token)
    _patch_async(client, "_resolve_client_version", fake_version)

    with pytest.raises(IntegrityChallengeError):
        asyncio.run(client._raw_gql({"query": "x"}, require_integrity=True))


def test_auth_error_on_401() -> None:
    client = _client()

    async def fake_post(payload, headers):
        return 401, "unauthorized"

    async def fake_token(force: bool = False):
        return "itok"

    _patch_async(client, "_post_gql", fake_post)
    _patch_async(client, "get_integrity_token", fake_token)

    with pytest.raises(AuthError):
        asyncio.run(client._raw_gql({"query": "x"}))


def test_rate_limit_error() -> None:
    client = _client()

    async def fake_post(payload, headers):
        return 429, "slow down"

    async def fake_token(force: bool = False):
        return "itok"

    _patch_async(client, "_post_gql", fake_post)
    _patch_async(client, "get_integrity_token", fake_token)

    with pytest.raises(RateLimitError):
        asyncio.run(client._raw_gql({"query": "x"}))


def test_fetch_current_user() -> None:
    client = _client()

    async def fake_raw(payload, require_integrity=False, allow_integrity=True, client_id=None):
        return {
            "data": {
                "currentUser": {
                    "id": "42",
                    "login": "tester",
                    "displayName": "Tester",
                    "profileImageURL": "https://cdn.example/avatar.png",
                }
            }
        }

    _patch_async(client, "_raw_gql", fake_raw)
    user = asyncio.run(client.fetch_current_user())
    assert user == {
        "id": "42",
        "login": "tester",
        "display_name": "Tester",
        "avatar_url": "https://cdn.example/avatar.png",
    }


def test_fetch_channels_parses_avatar_url() -> None:
    client = _client()
    payloads: list[dict] = []

    async def fake_raw(payload, require_integrity=False, allow_integrity=True, client_id=None):
        payloads.append(payload)
        return {
            "data": {
                "u0": {
                    "id": "1001",
                    "login": "xqc",
                    "displayName": "xQc",
                    "profileImageURL": "https://cdn.example/xqc-100x100.png",
                    "channel": {"id": "1001"},
                    "stream": None,
                }
            }
        }

    _patch_async(client, "_raw_gql", fake_raw)
    infos = asyncio.run(client.fetch_channels(["xqc"]))
    info = infos["xqc"]
    assert info is not None
    assert info.display_name == "xQc"
    assert info.avatar_url == "https://cdn.example/xqc-100x100.png"
    assert "profileImageURL(width: 300)" in payloads[0]["query"]


def test_fetch_community_points() -> None:
    client = _client()

    async def fake_raw(payload, require_integrity=False, allow_integrity=True, client_id=None):
        return {
            "data": {
                "community": {
                    "id": "1",
                    "login": "chan",
                    "channel": {
                        "id": "1",
                        "self": {
                            "id": "u",
                            "communityPoints": {
                                "balance": 1234,
                                "availableClaim": {"id": "claim-1"},
                            },
                        },
                    },
                }
            }
        }

    _patch_async(client, "_raw_gql", fake_raw)
    points = asyncio.run(client.fetch_community_points("1"))
    assert points is not None
    assert points.available
    assert points.balance == 1234
    assert points.available_claim_id == "claim-1"
    assert points.subscribed is None


def test_fetch_community_points_detects_subscription() -> None:
    def run_with(multipliers):
        client = _client()

        async def fake_raw(payload, require_integrity=False, allow_integrity=True, client_id=None):
            return {
                "data": {
                    "community": {
                        "id": "1",
                        "login": "chan",
                        "channel": {
                            "id": "1",
                            "self": {
                                "id": "u",
                                "communityPoints": {
                                    "balance": 10,
                                    "availableClaim": None,
                                    "activeMultipliers": multipliers,
                                },
                            },
                        },
                    }
                }
            }

        _patch_async(client, "_raw_gql", fake_raw)
        points = asyncio.run(client.fetch_community_points("1"))
        assert points is not None
        return points.subscribed

    assert run_with([{"reasonCode": "WATCH", "factor": 1}]) is False
    assert run_with([{"reasonCode": "SUB_T1", "factor": 1.2}]) is True
    assert run_with([{"reasonCode": "SUB_T3", "factor": 2.0}]) is True
    assert run_with([]) is False


def test_fetch_followed_logins_paginates() -> None:
    client = _client()
    payloads: list[dict] = []
    pages = deque(
        [
            {
                "user": {
                    "follows": {
                        "edges": [
                            {"cursor": "c1", "node": {"id": "1", "login": "Alpha"}}
                        ],
                        "pageInfo": {"hasNextPage": True},
                    }
                }
            },
            {
                "user": {
                    "follows": {
                        "edges": [
                            {"cursor": "c2", "node": {"id": "2", "login": "Beta"}}
                        ],
                        "pageInfo": {"hasNextPage": False},
                    }
                }
            },
        ]
    )

    async def fake_raw(payload, require_integrity=False, allow_integrity=True, client_id=None):
        payloads.append(payload)
        return {"data": pages.popleft()}

    _patch_async(client, "_raw_gql", fake_raw)
    logins = asyncio.run(client.fetch_followed_logins())
    assert logins == {"alpha", "beta"}
    assert len(payloads) == 2
    assert payloads[0]["operationName"] == "ChannelFollows"
    assert payloads[0]["extensions"]["persistedQuery"]["sha256Hash"] == CHANNEL_FOLLOWS_HASH
    assert payloads[0]["variables"] == {"limit": 100, "order": "ASC"}
    assert payloads[1]["variables"]["cursor"] == "c1"


def test_fetch_followed_logins_unknown_when_no_user() -> None:
    client = _client()

    async def fake_raw(payload, require_integrity=False, allow_integrity=True, client_id=None):
        return {"data": {"user": None}}

    _patch_async(client, "_raw_gql", fake_raw)
    assert asyncio.run(client.fetch_followed_logins()) is None


def test_claim_success_and_error() -> None:
    client = _client()
    payloads: list[dict] = []

    async def success(payload, require_integrity=False, allow_integrity=True, client_id=None):
        payloads.append(payload)
        return {
            "data": {
                "claimCommunityPoints": {
                    "claim": {
                        "id": "c1",
                        "multipliers": [{"factor": 0.5, "reasonCode": "SUB"}],
                        "pointsEarnedBaseline": 50,
                        "pointsEarnedTotal": 75,
                    },
                    "currentPoints": 999,
                    "error": None,
                }
            }
        }

    _patch_async(client, "_raw_gql", success)
    outcome = asyncio.run(client.claim_channel_points("1", "c1"))
    assert outcome.ok
    assert outcome.points_earned_total == 75
    assert outcome.current_points == 999
    assert "query" not in payloads[0]
    persisted = payloads[0]["extensions"]["persistedQuery"]
    assert persisted["sha256Hash"] == CLAIM_POINTS_HASH
    assert persisted["version"] == 1

    async def failure(payload, require_integrity=False, allow_integrity=True, client_id=None):
        return {
            "data": {
                "claimCommunityPoints": {
                    "claim": None,
                    "currentPoints": None,
                    "error": {"code": "CLAIM_ALREADY_CLAIMED"},
                }
            }
        }

    _patch_async(client, "_raw_gql", failure)
    outcome = asyncio.run(client.claim_channel_points("1", "c1"))
    assert not outcome.ok
    assert outcome.error_code == "CLAIM_ALREADY_CLAIMED"


def test_claim_tries_tv_client_then_web_without_integrity_then_integrity() -> None:
    client = _client()
    calls: list[tuple[bool, bool, str | None]] = []

    async def challenged(payload, require_integrity=False, allow_integrity=True, client_id=None):
        calls.append((require_integrity, allow_integrity, client_id))
        if len(calls) <= 2:
            raise IntegrityChallengeError("challenge")
        return {
            "data": {
                "claimCommunityPoints": {
                    "claim": {
                        "id": "c1",
                        "multipliers": [],
                        "pointsEarnedBaseline": 50,
                        "pointsEarnedTotal": 50,
                    },
                    "currentPoints": 1000,
                    "error": None,
                }
            }
        }

    _patch_async(client, "_raw_gql", challenged)
    outcome = asyncio.run(client.claim_channel_points("1", "c1"))
    assert outcome.ok
    assert calls[0] == (False, False, TV_CLIENT_ID)
    assert calls[1] == (False, False, None)
    assert calls[2] == (True, True, None)


def test_claim_tv_client_auth_failure_falls_back_to_web() -> None:
    from miner.gql import GraphQLError

    client = _client()
    calls: list[str | None] = []

    async def fallback(payload, require_integrity=False, allow_integrity=True, client_id=None):
        calls.append(client_id)
        if client_id == TV_CLIENT_ID:
            raise GraphQLError("ClaimCommunityPoints", "unauthenticated", "Unauthenticated")
        return {
            "data": {
                "claimCommunityPoints": {
                    "claim": {
                        "id": "c1",
                        "multipliers": [],
                        "pointsEarnedBaseline": 50,
                        "pointsEarnedTotal": 50,
                    },
                    "currentPoints": 1000,
                    "error": None,
                }
            }
        }

    _patch_async(client, "_raw_gql", fallback)
    outcome = asyncio.run(client.claim_channel_points("1", "c1"))
    assert outcome.ok
    assert calls == [TV_CLIENT_ID, None]


def test_make_prediction_success_and_error() -> None:
    client = _client()
    calls: list[tuple[dict, bool, bool]] = []

    async def success(payload, require_integrity=False, allow_integrity=True, client_id=None):
        calls.append((payload, require_integrity, allow_integrity))
        return {"data": {"makePrediction": {"error": None}}}

    _patch_async(client, "_raw_gql", success)
    outcome = asyncio.run(client.make_prediction("event-1", "outcome-1", 250))
    assert outcome.ok is True
    assert outcome.points == 250
    assert outcome.event_id == "event-1"
    payload, require_integrity, allow_integrity = calls[0]
    assert require_integrity is False
    assert allow_integrity is False
    assert "query" not in payload
    assert payload["extensions"]["persistedQuery"]["sha256Hash"] == MAKE_PREDICTION_HASH
    assert payload["variables"]["input"]["outcomeID"] == "outcome-1"
    assert payload["variables"]["input"]["points"] == 250
    assert payload["variables"]["input"]["transactionID"]

    async def failure(payload, require_integrity=False, allow_integrity=True, client_id=None):
        return {"data": {"makePrediction": {"error": {"code": "NOT_ENOUGH_POINTS"}}}}

    _patch_async(client, "_raw_gql", failure)
    outcome = asyncio.run(client.make_prediction("event-1", "outcome-1", 250))
    assert outcome.ok is False
    assert outcome.error_code == "NOT_ENOUGH_POINTS"


def test_join_raid_success_and_payload() -> None:
    client = _client()
    calls: list[tuple[dict, bool, bool, str | None]] = []

    async def success(payload, require_integrity=False, allow_integrity=True, client_id=None):
        calls.append((payload, require_integrity, allow_integrity, client_id))
        return {
            "data": {
                "joinRaid": {
                    "raidID": "raid-123",
                    "__typename": "JoinRaidPayload",
                }
            }
        }

    _patch_async(client, "_raw_gql", success)
    outcome = asyncio.run(client.join_raid("raid-123"))
    assert outcome.ok is True
    assert outcome.raid_id == "raid-123"
    assert outcome.joined_id == "raid-123"
    payload, require_integrity, allow_integrity, client_id = calls[0]
    assert client_id == TV_CLIENT_ID
    assert require_integrity is False
    assert allow_integrity is False
    assert "query" not in payload
    assert payload["operationName"] == "JoinRaid"
    assert payload["extensions"]["persistedQuery"]["sha256Hash"] == JOIN_RAID_HASH
    assert payload["variables"] == {"input": {"raidID": "raid-123"}}


def test_join_raid_empty_payload_is_error() -> None:
    client = _client()

    async def empty(payload, require_integrity=False, allow_integrity=True, client_id=None):
        return {"data": {"joinRaid": {"__typename": "JoinRaidPayload"}}}

    _patch_async(client, "_raw_gql", empty)
    outcome = asyncio.run(client.join_raid("raid-404"))
    assert outcome.ok is False
    assert outcome.error_code == "NO_RAID_ID"


def _drops_progress_payload(
    *,
    requirement: str = "WATCH",
    status: str = "IN_PROGRESS",
    start_at: str = "2020-01-01T00:00:00Z",
    end_at: str = "2099-01-01T00:00:00Z",
) -> dict:
    return {
        "data": {
            "channelDropCampaignsProgress": [
                {
                    "id": "campaign-1",
                    "name": "Campaign",
                    "startAt": start_at,
                    "endAt": end_at,
                    "rewardGroups": [
                        {
                            "id": "group-1",
                            "progressCriteria": {"requirementType": requirement},
                            "self": {"status": status},
                        }
                    ],
                }
            ]
        }
    }


def test_fetch_channel_drops_uses_progress_query() -> None:
    def run_with(response: dict) -> tuple[bool, list[dict], list[str | None]]:
        client = _client()
        payloads: list[dict] = []
        client_ids: list[str | None] = []

        async def fake_raw(payload, require_integrity=False, allow_integrity=True, client_id=None):
            payloads.append(payload)
            client_ids.append(client_id)
            return response

        _patch_async(client, "_raw_gql", fake_raw)
        return asyncio.run(client.fetch_channel_drops("1001")), payloads, client_ids

    available, payloads, client_ids = run_with(_drops_progress_payload())
    assert available is True
    assert client_ids == [TV_CLIENT_ID]
    assert payloads[0]["operationName"] == "DropChannelCampaignsProgress"
    assert (
        payloads[0]["extensions"]["persistedQuery"]["sha256Hash"]
        == DROP_CHANNEL_CAMPAIGNS_HASH
    )
    assert payloads[0]["variables"] == {"channelID": "1001"}

    assert run_with(_drops_progress_payload(status="CLAIMED"))[0] is False
    assert run_with(_drops_progress_payload(requirement="SUB"))[0] is False
    assert run_with(_drops_progress_payload(start_at="2098-01-01T00:00:00Z"))[0] is False
    assert run_with(_drops_progress_payload(end_at="2021-01-01T00:00:00Z"))[0] is False


def test_fetch_channel_drops_falls_back_to_highlight() -> None:
    client = _client()
    operations: list[str] = []

    async def fake_raw(payload, require_integrity=False, allow_integrity=True, client_id=None):
        operation = payload["operationName"]
        operations.append(operation)
        if operation == "DropChannelCampaignsProgress":
            raise IntegrityChallengeError("challenge")
        return {
            "data": {
                "channel": {
                    "id": "1001",
                    "viewerDropCampaigns": [{"id": "c1", "name": "Drops"}],
                }
            }
        }

    _patch_async(client, "_raw_gql", fake_raw)
    assert asyncio.run(client.fetch_channel_drops("1001")) is True
    assert operations[:3] == ["DropChannelCampaignsProgress"] * 3
    assert operations[3] == "DropsHighlightService_AvailableDrops"

    # Пустой список кампаний на странице канала — дропсов нет.
    async def no_drops(payload, require_integrity=False, allow_integrity=True, client_id=None):
        if payload["operationName"] == "DropChannelCampaignsProgress":
            raise IntegrityChallengeError("challenge")
        assert payload["extensions"]["persistedQuery"]["sha256Hash"] == DROP_HIGHLIGHT_HASH
        return {"data": {"channel": {"id": "1001", "viewerDropCampaigns": None}}}

    _patch_async(client, "_raw_gql", no_drops)
    assert asyncio.run(client.fetch_channel_drops("1001")) is False


def test_fetch_drop_inventory_parses_rewards() -> None:
    client = _client()
    payloads: list[dict] = []

    async def fake_raw(payload, require_integrity=False, allow_integrity=True, client_id=None):
        payloads.append(payload)
        return {
            "data": {
                "currentUser": {
                    "id": "42",
                    "inventory": {
                        "dropCampaignsInProgress": [
                            {
                                "id": "campaign-1",
                                "name": "Campaign",
                                "game": {"id": "1", "name": "Game"},
                                "timeBasedDrops": [
                                    {
                                        "id": "drop-1",
                                        "name": "Reward",
                                        "requiredMinutesWatched": 60,
                                        "self": {
                                            "isClaimed": False,
                                            "dropInstanceID": "inst-1",
                                            "currentMinutesWatched": 60,
                                            "hasPreconditionsMet": True,
                                        },
                                    },
                                    {
                                        "id": "drop-2",
                                        "name": "Claimed",
                                        "requiredMinutesWatched": 30,
                                        "self": {
                                            "isClaimed": True,
                                            "dropInstanceID": None,
                                            "currentMinutesWatched": 30,
                                        },
                                    },
                                ],
                            }
                        ]
                    },
                }
            }
        }

    _patch_async(client, "_raw_gql", fake_raw)
    rewards = asyncio.run(client.fetch_drop_inventory())
    assert len(rewards) == 2
    first, second = rewards
    assert (first.instance_id, first.drop_id, first.name) == ("inst-1", "drop-1", "Reward")
    assert (first.campaign, first.game) == ("Campaign", "Game")
    assert (first.current_minutes, first.required_minutes, first.claimed) == (60, 60, False)
    assert second.instance_id == "" and second.claimed is True
    assert payloads[0]["operationName"] == "Inventory"
    assert payloads[0]["extensions"]["persistedQuery"]["sha256Hash"] == DROP_INVENTORY_HASH


def test_claim_drop_success_and_error() -> None:
    client = _client()
    payloads: list[tuple[dict, str | None]] = []

    async def success(payload, require_integrity=False, allow_integrity=True, client_id=None):
        payloads.append((payload, client_id))
        return {
            "data": {
                "claimDropRewards": {
                    "status": "ELIGIBLE_FOR_ALL",
                    "isUserAccountConnected": False,
                }
            }
        }

    _patch_async(client, "_raw_gql", success)
    outcome = asyncio.run(client.claim_drop("inst-1"))
    assert outcome.ok is True
    assert outcome.status == "ELIGIBLE_FOR_ALL"
    payload, client_id = payloads[0]
    assert client_id == TV_CLIENT_ID
    assert payload["operationName"] == "DropsPage_ClaimDropRewards"
    assert payload["extensions"]["persistedQuery"]["sha256Hash"] == CLAIM_DROP_HASH
    assert payload["variables"] == {"input": {"dropInstanceID": "inst-1"}}

    async def failure(payload, require_integrity=False, allow_integrity=True, client_id=None):
        return {"data": {"claimDropRewards": {"status": "INELIGIBLE"}}}

    _patch_async(client, "_raw_gql", failure)
    outcome = asyncio.run(client.claim_drop("inst-2"))
    assert outcome.ok is False
    assert outcome.status == "INELIGIBLE"
    assert outcome.error_code == "INELIGIBLE"
