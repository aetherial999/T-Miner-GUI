"""Асинхронный клиент внутреннего GraphQL Twitch (gql.twitch.tv).

Используются только публичные веб-эндпоинты Twitch:
  * CurrentUser                         — проверка OAuth-токена;
  * StreamInfoBatch                     — id канала, статус эфира, игра;
  * CommunityPointsAvailableClaim       — баланс и доступный бонус;
  * ClaimCommunityPoints                — получение бонусного сундука;
  * JoinRaid                            — присоединение к рейду стримера;
  * PlaybackAccessToken                 — «начало просмотра»;
  * SendEvents (Spade, GZIP_B64)        — телеметрия video-play / minute-watched;
  * POST /integrity                     — Client-Integrity токен.

Клиент создаётся на пару «аккаунт + прокси»: у каждого свой HTTP-пул,
свой integrity-токен и своя версия веб-клиента. Состояние устройства общее
для аккаунта и передаётся объектом :class:`SessionState`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiohttp

from .constants import (
    BROWSER_UA,
    CLIENT_VERSION_TTL_SECONDS,
    DEFAULT_CLIENT_ID,
    FALLBACK_CLIENT_VERSION,
    GQL_URL,
    INTEGRITY_REFRESH_FRACTION,
    INTEGRITY_URL,
    TWITCH_HOME_URL,
    TV_CLIENT_ID,
)
from .net import create_http_session, request_proxy
from .spade import encode_spade_events
from .state import SessionState, new_session_state, save_session_state

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Исключения
# ---------------------------------------------------------------------------


class TwitchError(Exception):
    """Базовая ошибка клиента Twitch."""


class AuthError(TwitchError):
    """OAuth-токен отсутствует, истёк или отклонён Twitch."""


class RateLimitError(TwitchError):
    """Twitch ограничил частоту запросов (HTTP 429)."""


class IntegrityChallengeError(TwitchError):
    """Twitch требует integrity-check, который не удалось пройти."""

    def __init__(self, message: str, *, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


class GraphQLError(TwitchError):
    """GraphQL вернул ошибку в поле errors."""

    def __init__(self, operation: str, message: str, code: str | None = None) -> None:
        self.operation = operation
        self.message = message
        self.code = code
        suffix = f" [code={code}]" if code else ""
        super().__init__(f"{operation}: {message}{suffix}")


class SpadeError(TwitchError):
    """Ошибка отправки Spade-событий."""


# ---------------------------------------------------------------------------
# Модели данных
# ---------------------------------------------------------------------------


@dataclass
class ClientOptions:
    token: str
    client_id: str = DEFAULT_CLIENT_ID
    client_version: str | None = None
    proxy: str = ""
    language: str = "en"

    @property
    def received_language(self) -> str:
        return "en-US" if self.language == "en" else self.language


@dataclass
class ChannelInfo:
    login: str
    user_id: str
    display_name: str
    live: bool = False
    stream_id: str | None = None
    viewers: int | None = None
    game_id: str | None = None
    game_name: str | None = None
    broadcaster_software: str | None = None
    avatar_url: str = ""


@dataclass
class PointsInfo:
    channel_id: str
    channel_login: str | None
    balance: int | None
    available_claim_id: str | None
    available: bool  # False, если баллы недоступны для канала/аккаунта
    subscribed: bool | None = None  # подписка на канал (Twitch Sub / Prime)


@dataclass
class ClaimOutcome:
    ok: bool
    error_code: str | None = None
    claim_id: str | None = None
    points_earned_total: int | None = None
    points_earned_baseline: int | None = None
    current_points: int | None = None
    multipliers: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PredictionOutcome:
    ok: bool
    error_code: str | None = None
    event_id: str = ""
    outcome_id: str = ""
    points: int = 0


@dataclass
class RaidOutcome:
    ok: bool
    raid_id: str = ""
    joined_id: str = ""
    error_code: str | None = None


@dataclass
class DropReward:
    instance_id: str = ""
    drop_id: str = ""
    name: str = ""
    campaign: str = ""
    game: str = ""
    current_minutes: int | None = None
    required_minutes: int | None = None
    claimed: bool = False


@dataclass
class DropClaimOutcome:
    ok: bool
    status: str = ""
    error_code: str | None = None


# ---------------------------------------------------------------------------
# GraphQL-документы
# ---------------------------------------------------------------------------

Q_CURRENT_USER = """
query CurrentUser {
  currentUser {
    id
    login
    displayName
    profileImageURL(width: 300)
  }
}
""".strip()

Q_COMMUNITY_POINTS = """
query CommunityPointsAvailableClaim($channelID: ID!) {
  community: user(id: $channelID) {
    id
    login
    channel {
      id
      self {
        id
        communityPoints {
          balance
          availableClaim {
            id
          }
          activeMultipliers {
            factor
            reasonCode
          }
        }
      }
    }
  }
}
""".strip()

M_CLAIM_POINTS = """
mutation ClaimCommunityPoints($input: ClaimCommunityPointsInput!) {
  claimCommunityPoints(input: $input) {
    claim {
      id
      multipliers {
        factor
        reasonCode
      }
      pointsEarnedBaseline
      pointsEarnedTotal
    }
    currentPoints
    error {
      code
    }
  }
}
""".strip()

Q_PLAYBACK_TOKEN = """
query PlaybackAccessToken($login: String!, $playerType: String!, $platform: String!) {
  streamPlaybackAccessToken(
    channelName: $login
    params: {platform: $platform, playerBackend: "mediaplayer", playerType: $playerType}
  ) {
    value
    signature
  }
}
""".strip()

M_SEND_EVENTS = """
mutation SendEvents($input: SendSpadeEventsInput!) {
  sendSpadeEvents(input: $input) {
    statusCode
  }
}
""".strip()

M_MAKE_PREDICTION = """
mutation MakePrediction($input: MakePredictionInput!) {
  makePrediction(input: $input) {
    error {
      code
    }
  }
}
""".strip()

M_JOIN_RAID = """
mutation JoinRaid($input: JoinRaidInput!) {
  joinRaid(input: $input) {
    raidID
  }
}
""".strip()

Q_CHANNEL_DROP_CAMPAIGNS = """
query DropChannelCampaignsProgress($channelID: ID!) {
  channelDropCampaignsProgress(channelID: $channelID) {
    id
    name
    startAt
    endAt
    isPermanentlyDismissible
    game {
      id
      name
    }
    rewardGroups {
      id
      name
      progressCriteria {
        requirementType
        isAutoProgressable
        requirements {
          minutesWatched
          subs
          turboSubs
        }
        categories {
          id
          displayName
        }
        channels {
          id
        }
      }
      rewards {
        id
        name
        distributionType
        accountLinkURL
        isAccountConnected
      }
      self {
        status
        currentMinutesWatched
        currentSubs
        grantCount
        nextEligibleAt
      }
    }
  }
}
""".strip()

Q_CHANNEL_DROPS_HIGHLIGHT = """
query DropsHighlightService_AvailableDrops($channelID: ID!) {
  channel(id: $channelID) {
    id
    viewerDropCampaigns {
      id
      name
      endAt
      game {
        id
        name
      }
      timeBasedDrops {
        id
        name
        requiredMinutesWatched
        startAt
        endAt
      }
    }
  }
}
""".strip()

Q_DROP_INVENTORY = """
query Inventory($fetchRewardCampaigns: Boolean!) {
  currentUser {
    id
    inventory {
      dropCampaignsInProgress @include(if: $fetchRewardCampaigns) {
        id
        name
        status
        startAt
        endAt
        self {
          isAccountConnected
        }
        game {
          id
          name
        }
        timeBasedDrops {
          id
          name
          requiredMinutesWatched
          self {
            isClaimed
            dropInstanceID
            currentMinutesWatched
            hasPreconditionsMet
          }
        }
      }
    }
  }
}
""".strip()

M_CLAIM_DROP = """
mutation DropsPage_ClaimDropRewards($input: ClaimDropRewardsInput!) {
  claimDropRewards(input: $input) {
    status
    isUserAccountConnected
  }
}
""".strip()

Q_CHANNEL_FOLLOWS = """
query ChannelFollows($limit: Int, $order: SortOrder, $cursor: Cursor) {
  user {
    follows(first: $limit, order: $order, after: $cursor) {
      edges {
        cursor
        node {
          id
          login
        }
      }
      pageInfo {
        hasNextPage
      }
    }
  }
}
""".strip()

# Persisted-query хэши (как у веб-клиента и референсного майнера). Twitch
# принимает их без Client-Integrity, тогда как запрос с сырым текстом query
# чаще уходит на integrity-check.
CLAIM_POINTS_HASH = "46aaeebe02c99afdf4fc97c7c0cba964124bf6b0af229395f1f6d1feed05b3d0"
MAKE_PREDICTION_HASH = "b44682ecc88358817009f20e69d75081b1e58825bb40aa53d5dbadcc17c881d8"
JOIN_RAID_HASH = "c6a332a86d1087fbbb1a8623aa01bd1313d2386e7c63be60fdb2d1901f01a4ae"
CHANNEL_FOLLOWS_HASH = "eecf815273d3d949e5cf0085cc5084cd8a1b5b7b6f7990cf43cb0beadf546907"
DROP_CHANNEL_CAMPAIGNS_HASH = "a9778563e6f7ef878891dcc4049c263ec376c1ef5c1ad69395c3d8aef7f455e4"
DROP_HIGHLIGHT_HASH = "782dad0f032942260171d2d80a654f88bdd0c5a9dddc392e9bc92218a0f42d20"
DROP_INVENTORY_HASH = "3ab317a5753b25125f47d4ce962ebe928ff4e85047b77508340c94ebc20b6230"
CLAIM_DROP_HASH = "a455deea71bdc9015b78eb49f4acfbce8baa7ccbedd28e549bb025bd0f751930"

_SUBSCRIPTION_REASONS = {"SUB_T1", "SUB_T2", "SUB_T3"}
_DROP_CLAIM_SUCCESS = {"ELIGIBLE_FOR_ALL", "DROP_INSTANCE_ALREADY_CLAIMED"}

_BATCH_SIZE = 20


def _build_stream_info_batch(count: int) -> str:
    var_defs = ", ".join(f"$l{i}: String!" for i in range(count))
    selections = " ".join(
        f"u{i}: user(login: $l{i}) {{ id login displayName profileImageURL(width: 300) channel {{ id }} "
        f"stream {{ id viewersCount game {{ id name }} broadcasterSoftware }} }}"
        for i in range(count)
    )
    return f"query StreamInfoBatch({var_defs}) {{ {selections} }}"


# ---------------------------------------------------------------------------
# Клиент
# ---------------------------------------------------------------------------


class TwitchGQL:
    def __init__(
        self,
        options: ClientOptions,
        state: SessionState,
        *,
        state_dir: Path | None = None,
        label: str = "",
    ) -> None:
        self.options = options
        self.state = state
        self.state_dir = state_dir
        self.label = label
        self.token = options.token
        self.client_id = options.client_id or DEFAULT_CLIENT_ID
        self.proxy = options.proxy
        self.user: dict[str, str] | None = None

        self._manual_version = (options.client_version or "").strip() or None
        self.client_version: str = self._manual_version or state.client_version or FALLBACK_CLIENT_VERSION
        self._version_synced_at: float = state.client_version_fetched_at if state.client_version else 0.0

        self._http: aiohttp.ClientSession | None = None
        self._integrity_token: str | None = None
        self._integrity_refresh_at: float = 0.0
        self._integrity_retry_at: float = 0.0
        self._integrity_lock = asyncio.Lock()

    # --- жизненный цикл ---------------------------------------------------

    @property
    def is_open(self) -> bool:
        return self._http is not None and not self._http.closed

    async def open(self) -> None:
        if self.is_open:
            return
        self._http = await create_http_session(self.proxy)
        try:
            await self._resolve_client_version(force=False)
        except Exception:
            await self.close()
            raise

    async def close(self) -> None:
        if self._http is not None and not self._http.closed:
            await self._http.close()
        self._http = None

    async def __aenter__(self) -> "TwitchGQL":
        await self.open()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    @property
    def http_session(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            raise TwitchError("HTTP-сессия TwitchGQL ещё не открыта")
        return self._http

    # --- Client-Version (buildID сайта) -----------------------------------

    def _adopt_state_version(self) -> None:
        if self._manual_version:
            return
        if self.state.client_version and self.state.client_version_fetched_at > self._version_synced_at:
            self.client_version = self.state.client_version
            self._version_synced_at = self.state.client_version_fetched_at

    async def _resolve_client_version(self, *, force: bool) -> str:
        if self._manual_version:
            self.client_version = self._manual_version
            return self.client_version

        self._adopt_state_version()
        now = time.time()
        if (
            not force
            and self.state.client_version
            and now - self.state.client_version_fetched_at < CLIENT_VERSION_TTL_SECONDS
        ):
            self.client_version = self.state.client_version
            self._version_synced_at = self.state.client_version_fetched_at
            return self.client_version

        http = self.http_session
        try:
            headers = {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            }
            async with http.get(
                TWITCH_HOME_URL,
                headers=headers,
                proxy=request_proxy(self.proxy),
                timeout=aiohttp.ClientTimeout(total=20.0),
            ) as resp:
                if resp.status != 200:
                    raise TwitchError(f"HTTP {resp.status}")
                html = await resp.text(errors="ignore")
            match = re.search(r'window\.__twilightBuildID="([0-9a-fA-F-]{36})"', html)
            if not match:
                match = re.search(r'"buildId"\s*:\s*"([0-9a-fA-F-]{36})"', html)
            if not match:
                raise TwitchError("buildID не найден в HTML twitch.tv")
            version = match.group(1)
            changed = version != self.client_version
            self.client_version = version
            self.state.client_version = version
            self.state.client_version_fetched_at = now
            self._version_synced_at = now
            self._save_state()
            if changed:
                logger.info("Client-Version Twitch: %s", version)
            else:
                logger.debug("Client-Version Twitch подтверждён: %s", version)
        except Exception as exc:  # noqa: BLE001 - фолбэк обязателен
            self._adopt_state_version()
            source = "кэш" if self.state.client_version else "встроенное значение"
            logger.warning(
                "Не удалось получить актуальный Client-Version с twitch.tv (%s); использую %s %s",
                exc,
                source,
                self.client_version,
            )
        return self.client_version

    def _save_state(self) -> None:
        if self.state_dir is not None:
            save_session_state(self.state, self.state_dir)

    def invalidate_integrity(self) -> None:
        self._integrity_token = None
        self._integrity_refresh_at = 0.0

    def invalidate_client_version(self) -> None:
        if not self._manual_version:
            self.state.client_version_fetched_at = 0.0
            self._version_synced_at = 0.0

    # --- заголовки ---------------------------------------------------------

    def _base_headers(self) -> dict[str, str]:
        return {
            "Client-Id": self.client_id,
            "Client-Version": self.client_version,
            "X-Device-Id": self.state.device_id,
            "Client-Session-Id": self.state.app_session_id,
            "Client-Request-Id": secrets.token_urlsafe(24),
            "Accept-Language": "en-US",
            "User-Agent": BROWSER_UA,
            "Origin": "https://www.twitch.tv",
            "Referer": "https://www.twitch.tv/",
        }

    def _gql_headers(
        self, integrity_token: str | None, *, client_id: str | None = None
    ) -> dict[str, str]:
        self._adopt_state_version()
        # Минимальный набор заголовков, как в веб-клиенте и референсном
        # майнере (rdavydov): без лишних Origin/Referer/Client-Request-Id.
        headers = {
            "Client-Id": client_id or self.client_id,
            "Client-Version": self.client_version,
            "X-Device-Id": self.state.device_id,
            "Client-Session-Id": self.state.app_session_id,
            "User-Agent": BROWSER_UA,
        }
        if self.token:
            headers["Authorization"] = f"OAuth {self.token}"
        if integrity_token:
            headers["Client-Integrity"] = integrity_token
        return headers

    def _integrity_headers(self, *, include_auth: bool) -> dict[str, str]:
        headers = self._base_headers()
        headers["Accept"] = "*/*"
        if include_auth and self.token:
            headers["Authorization"] = f"OAuth {self.token}"
        return headers

    # --- Client-Integrity --------------------------------------------------

    def _cached_integrity_token(self) -> str | None:
        if self._integrity_token and time.time() < self._integrity_refresh_at:
            return self._integrity_token
        return None

    async def _post_integrity(self, headers: dict[str, str]) -> tuple[int, str]:
        http = self.http_session
        try:
            async with http.post(
                INTEGRITY_URL,
                headers=headers,
                json={},
                proxy=request_proxy(self.proxy),
                timeout=aiohttp.ClientTimeout(total=30.0),
            ) as resp:
                return resp.status, await resp.text()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            raise IntegrityChallengeError(f"Не удалось запросить integrity-токен: {exc}") from exc

    async def get_integrity_token(self, *, force: bool = False) -> str:
        """POST /integrity с OAuth-токеном; возвращает Client-Integrity токен."""
        async with self._integrity_lock:
            now = time.time()
            if not force and self._integrity_token and now < self._integrity_refresh_at:
                return self._integrity_token

            status, text = await self._post_integrity(self._integrity_headers(include_auth=True))
            if status in (401, 403) and self.token:
                # /integrity может не принимать OAuth-заголовок — пробуем без него.
                status, text = await self._post_integrity(self._integrity_headers(include_auth=False))

            if status in (401, 403):
                raise AuthError(
                    f"Twitch отклонил OAuth-токен при запросе integrity-токена (HTTP {status}). "
                    "Обновите OAuth-токен аккаунта."
                )
            if status == 429:
                raise RateLimitError("Twitch ограничил запросы к /integrity (HTTP 429).")
            if status != 200:
                raise IntegrityChallengeError(f"/integrity вернул HTTP {status}: {text[:200]}")

            try:
                body = json.loads(text)
            except ValueError as exc:
                raise IntegrityChallengeError("/integrity вернул не-JSON") from exc
            token = body.get("token") if isinstance(body, dict) else None
            if not isinstance(token, str) or not token:
                raise IntegrityChallengeError(f"/integrity не вернул token: {str(body)[:200]}")

            expiration = body.get("expiration")
            if isinstance(expiration, (int, float)):
                expires_at = expiration / 1000.0 if expiration > 1e12 else float(expiration)
            else:
                expires_at = now + 3600.0
            if expires_at <= now:
                expires_at = now + 600.0
            lifetime = expires_at - now
            self._integrity_token = token
            self._integrity_refresh_at = now + lifetime * INTEGRITY_REFRESH_FRACTION
            self._integrity_retry_at = 0.0
            logger.info("Получен integrity-токен (действует ещё ~%d мин)", int(lifetime // 60))
            return token

    # --- низкоуровневые запросы -------------------------------------------

    async def _post_gql(self, payload: dict[str, Any], headers: dict[str, str]) -> tuple[int, str]:
        http = self.http_session
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                async with http.post(
                    GQL_URL,
                    json=payload,
                    headers=headers,
                    proxy=request_proxy(self.proxy),
                ) as resp:
                    return resp.status, await resp.text()
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                last_exc = exc
                if attempt == 0:
                    await asyncio.sleep(1.0 + random.random())
                    continue
                raise TwitchError(f"Сетевая ошибка при запросе к Twitch GQL: {exc}") from exc
        raise TwitchError(f"Сетевая ошибка при запросе к Twitch GQL: {last_exc}")

    async def _raw_gql(
        self,
        payload: dict[str, Any],
        *,
        require_integrity: bool = False,
        allow_integrity: bool = True,
        client_id: str | None = None,
    ) -> dict[str, Any]:
        """POST /gql с обработкой challenge=integrity (до трёх попыток)."""
        last_detail = ""
        for attempt in range(3):
            # Первый запрос отправляем без Client-Integrity, как обычный веб-клиент
            # до получения токена. Токен подключается только при challenge.
            token = None
            if allow_integrity and (require_integrity or attempt > 0):
                token = self._cached_integrity_token()
                if token is None:
                    token = await self.get_integrity_token()
            headers = self._gql_headers(token, client_id=client_id)
            status, text = await self._post_gql(payload, headers)

            if status in (401, 403):
                raise AuthError(
                    f"Twitch отклонил OAuth-токен (HTTP {status}). Проверьте токен аккаунта."
                )
            if status == 429:
                raise RateLimitError("Twitch ограничил частоту запросов (HTTP 429).")
            if status >= 500 and attempt < 2:
                await asyncio.sleep(1.0 + random.random())
                continue
            if status >= 400:
                raise TwitchError(f"GraphQL HTTP {status}: {text[:300]}")

            try:
                data = json.loads(text)
            except ValueError as exc:
                raise TwitchError(f"GraphQL вернул не-JSON (HTTP {status}): {text[:200]}") from exc
            if not isinstance(data, dict):
                raise TwitchError("GraphQL вернул неожиданный JSON (ожидался объект)")

            errors = data.get("errors") or []
            extensions = data.get("extensions") or {}
            challenge = extensions.get("challenge") if isinstance(extensions, dict) else None
            challenge_type = challenge.get("type") if isinstance(challenge, dict) else None
            integrity_failed = challenge_type == "integrity" or any(
                isinstance(err, dict)
                and isinstance(err.get("extensions"), dict)
                and err["extensions"].get("code") == "IntegrityCheckFailed"
                for err in errors
            )

            if integrity_failed:
                last_detail = str(challenge or errors)[:300]
                if not allow_integrity:
                    raise IntegrityChallengeError(
                        "Twitch потребовал integrity-check для запроса.",
                        detail=last_detail,
                    )
                if attempt >= 2:
                    raise IntegrityChallengeError(
                        "Twitch отклонил запрос по integrity-check даже после обновления "
                        "токена и Client-Version. Возможные причины: устаревший/чужой "
                        "OAuth-токен, блокировка Kasada, изменения API Twitch.",
                        detail=last_detail,
                    )
                if attempt == 1:
                    logger.warning(
                        "Повторный integrity-challenge — обновляю Client-Version и integrity-токен"
                    )
                    try:
                        await self._resolve_client_version(force=True)
                    except TwitchError:
                        pass
                else:
                    logger.info(
                        "Twitch требует integrity-check — обновляю integrity-токен и повторяю запрос"
                    )
                require_integrity = True
                await self.get_integrity_token(force=True)
                continue

            if challenge_type:
                raise TwitchError(f"Twitch вернул неподдерживаемый challenge: {challenge}")

            return data

        raise IntegrityChallengeError("Не удалось выполнить GraphQL-запрос из-за integrity-check.", detail=last_detail)

    async def _gql(
        self,
        operation: str,
        query: str,
        variables: dict[str, Any] | None = None,
        *,
        require_integrity: bool = False,
        allow_integrity: bool = True,
        persisted_hash: str | None = None,
        client_id: str | None = None,
    ) -> dict[str, Any]:
        if persisted_hash:
            payload = {
                "operationName": operation,
                "extensions": {
                    "persistedQuery": {"version": 1, "sha256Hash": persisted_hash}
                },
                "variables": variables or {},
            }
        else:
            payload = {"operationName": operation, "query": query, "variables": variables or {}}
        data = await self._raw_gql(
            payload,
            require_integrity=require_integrity,
            allow_integrity=allow_integrity,
            client_id=client_id,
        )
        errors = data.get("errors") or []
        if errors:
            first = errors[0] if isinstance(errors[0], dict) else {"message": str(errors[0])}
            extensions = first.get("extensions") if isinstance(first.get("extensions"), dict) else {}
            code = extensions.get("code")
            raise GraphQLError(operation, str(first.get("message") or first), str(code) if code else None)
        body = data.get("data")
        if not isinstance(body, dict):
            raise GraphQLError(operation, "ответ GraphQL не содержит объекта data")
        return body

    async def _gql_persisted(
        self,
        operation: str,
        query: str,
        variables: dict[str, Any],
        persisted_hash: str,
        *,
        require_integrity: bool = False,
        allow_integrity: bool = True,
        client_id: str | None = None,
    ) -> dict[str, Any]:
        """Запрос через persisted query; при PersistedQueryNotFound — inline-фолбэк."""
        try:
            return await self._gql(
                operation,
                query,
                variables,
                require_integrity=require_integrity,
                allow_integrity=allow_integrity,
                persisted_hash=persisted_hash,
                client_id=client_id,
            )
        except GraphQLError as exc:
            code = (exc.code or "").upper()
            text = (exc.message or "").lower()
            if code != "PERSISTED_QUERY_NOT_FOUND" and "persistedquery" not in text:
                raise
            logger.warning(
                "Persisted query %s не найден на сервере — повторяю inline-запросом",
                operation,
            )
            return await self._gql(
                operation,
                query,
                variables,
                require_integrity=require_integrity,
                allow_integrity=allow_integrity,
                client_id=client_id,
            )

    async def _tv_first_gql(
        self,
        operation: str,
        query: str,
        variables: dict[str, Any],
        persisted_hash: str,
    ) -> dict[str, Any]:
        """Запрос/мутация, которые Twitch пропускает через TV-клиент без integrity.

        Сначала пробуем TV Client-Id без Client-Integrity — так работает
        референсный майнер rdavydov и Twitch не присылает integrity-challenge.
        Если TV-клиент не принял токен или всё же запросил integrity —
        откатываемся на веб-клиент: без заголовка, а по challenge — с токеном.
        """
        unauth_codes = {"UNAUTHENTICATED", "UNAUTHORIZED", "INVALID_TOKEN"}
        try:
            return await self._gql_persisted(
                operation,
                query,
                variables,
                persisted_hash,
                client_id=TV_CLIENT_ID,
                allow_integrity=False,
                require_integrity=False,
            )
        except IntegrityChallengeError:
            logger.info(
                "TV-клиент получил integrity-check для %s — пробую веб-клиент", operation
            )
        except AuthError as exc:
            logger.info(
                "TV Client-Id не принят для %s (%s) — пробую веб-клиент", operation, exc
            )
        except GraphQLError as exc:
            if (exc.code or "").upper() not in unauth_codes:
                raise
            logger.info(
                "TV Client-Id не принял токен для %s (%s) — пробую веб-клиент",
                operation,
                exc,
            )

        try:
            return await self._gql_persisted(
                operation,
                query,
                variables,
                persisted_hash,
                allow_integrity=False,
            )
        except IntegrityChallengeError:
            logger.info(
                "Twitch запросил integrity-check для %s — повторяю с Client-Integrity",
                operation,
            )
            return await self._gql_persisted(
                operation,
                query,
                variables,
                persisted_hash,
                require_integrity=True,
            )

    async def _mutation_gql(
        self,
        operation: str,
        query: str,
        variables: dict[str, Any],
        persisted_hash: str,
    ) -> dict[str, Any]:
        """Мутация (бонус/прогноз/рейд/дроп): TV-клиент, затем веб с integrity."""
        return await self._tv_first_gql(operation, query, variables, persisted_hash)

    # --- операции ----------------------------------------------------------

    async def fetch_current_user(self) -> dict[str, str]:
        data = await self._gql("CurrentUser", Q_CURRENT_USER)
        current = data.get("currentUser")
        if not isinstance(current, dict) or not current.get("id"):
            raise AuthError(
                "OAuth-токен недействителен, истёк или не содержит пользователя. "
                "Скопируйте свежий auth-token из cookie twitch.tv."
            )
        user = {
            "id": str(current["id"]),
            "login": str(current.get("login") or ""),
            "display_name": str(current.get("displayName") or current.get("login") or ""),
            "avatar_url": str(current.get("profileImageURL") or ""),
        }
        self.user = user
        return user

    async def fetch_channels(self, logins: list[str]) -> dict[str, ChannelInfo | None]:
        """Пакетно получает id/статус/игру каналов. Ключ — логин в нижнем регистре."""
        unique = list(dict.fromkeys(login.strip().lower() for login in logins if login and login.strip()))
        result: dict[str, ChannelInfo | None] = {}
        for start in range(0, len(unique), _BATCH_SIZE):
            chunk = unique[start : start + _BATCH_SIZE]
            query = _build_stream_info_batch(len(chunk))
            variables = {f"l{i}": login for i, login in enumerate(chunk)}
            data = await self._gql("StreamInfoBatch", query, variables)
            for i, login in enumerate(chunk):
                node = data.get(f"u{i}")
                if not isinstance(node, dict) or not node.get("id"):
                    result[login] = None
                    continue
                stream = node.get("stream") if isinstance(node.get("stream"), dict) else None
                live = isinstance(stream, dict) and bool(stream.get("id"))
                info = ChannelInfo(
                    login=str(node.get("login") or login).lower(),
                    user_id=str(node["id"]),
                    display_name=str(node.get("displayName") or node.get("login") or login),
                    live=live,
                    avatar_url=str(node.get("profileImageURL") or ""),
                )
                if live and stream:
                    info.stream_id = str(stream["id"])
                    viewers = stream.get("viewersCount")
                    info.viewers = int(viewers) if isinstance(viewers, (int, float)) else None
                    game = stream.get("game") if isinstance(stream.get("game"), dict) else None
                    if game:
                        info.game_id = str(game["id"]) if game.get("id") is not None else None
                        info.game_name = str(game["name"]) if game.get("name") else None
                    software = stream.get("broadcasterSoftware")
                    info.broadcaster_software = str(software) if software else None
                result[login] = info
        return result

    async def fetch_followed_logins(self, *, max_pages: int = 20) -> set[str] | None:
        """Логины каналов, которые аккаунт отслеживает (Following) на Twitch.

        Возвращает ``None``, если Twitch не сообщил пользователя (нет валидной
        сессии) — вызывающий код оставляет статус неизвестным.
        """
        followed: set[str] = set()
        cursor: str | None = None
        for _ in range(max(1, max_pages)):
            variables: dict[str, Any] = {"limit": 100, "order": "ASC"}
            if cursor:
                variables["cursor"] = cursor
            data = await self._gql_persisted(
                "ChannelFollows",
                Q_CHANNEL_FOLLOWS,
                variables,
                CHANNEL_FOLLOWS_HASH,
            )
            user = data.get("user")
            if not isinstance(user, dict):
                return None
            follows = user.get("follows")
            if not isinstance(follows, dict):
                return followed
            edges = follows.get("edges")
            if not isinstance(edges, list):
                return followed
            next_cursor: str | None = None
            for edge in edges:
                if not isinstance(edge, dict):
                    continue
                node = edge.get("node")
                if isinstance(node, dict) and node.get("login"):
                    followed.add(str(node["login"]).strip().lower())
                if edge.get("cursor"):
                    next_cursor = str(edge["cursor"])
            page_info = follows.get("pageInfo")
            has_next = isinstance(page_info, dict) and bool(page_info.get("hasNextPage"))
            if not has_next or not next_cursor or next_cursor == cursor:
                break
            cursor = next_cursor
        return followed

    async def fetch_channel_drops(self, channel_id: str) -> bool:
        """Есть ли на канале доступные Twitch Drops для аккаунта.

        Сначала уточняем прогресс кампаний канала (учитываются только
        незавершённые WATCH-награды), при недоступности запроса — берём
        список кампаний со страницы канала (DropsHighlightService).
        """
        try:
            data = await self._tv_first_gql(
                "DropChannelCampaignsProgress",
                Q_CHANNEL_DROP_CAMPAIGNS,
                {"channelID": str(channel_id)},
                DROP_CHANNEL_CAMPAIGNS_HASH,
            )
            campaigns = data.get("channelDropCampaignsProgress")
            if isinstance(campaigns, list):
                now = datetime.now(timezone.utc)

                def parse_ts(value: Any) -> datetime | None:
                    if not value:
                        return None
                    try:
                        parsed = datetime.fromisoformat(
                            str(value).replace("Z", "+00:00")
                        )
                    except ValueError:
                        return None
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=timezone.utc)
                    return parsed

                for campaign in campaigns:
                    if not isinstance(campaign, dict):
                        continue
                    start_at = parse_ts(campaign.get("startAt"))
                    end_at = parse_ts(campaign.get("endAt"))
                    if start_at is not None and start_at > now:
                        continue
                    if end_at is not None and end_at < now:
                        continue
                    groups = campaign.get("rewardGroups")
                    if not isinstance(groups, list):
                        continue
                    for group in groups:
                        if not isinstance(group, dict):
                            continue
                        criteria = (
                            group.get("progressCriteria")
                            if isinstance(group.get("progressCriteria"), dict)
                            else {}
                        )
                        self_edge = (
                            group.get("self") if isinstance(group.get("self"), dict) else {}
                        )
                        requirement = str(criteria.get("requirementType") or "").upper()
                        status = str(self_edge.get("status") or "").upper()
                        if requirement == "WATCH" and status == "IN_PROGRESS":
                            return True
                return False
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - пробуем запасной запрос
            logger.debug(
                "DropChannelCampaignsProgress недоступен (%s) — проверяю DropsHighlightService",
                exc,
            )

        data = await self._gql_persisted(
            "DropsHighlightService_AvailableDrops",
            Q_CHANNEL_DROPS_HIGHLIGHT,
            {"channelID": str(channel_id)},
            DROP_HIGHLIGHT_HASH,
        )
        channel = data.get("channel")
        if not isinstance(channel, dict):
            return False
        campaigns = channel.get("viewerDropCampaigns")
        return isinstance(campaigns, list) and bool(campaigns)

    async def fetch_drop_inventory(self) -> list[DropReward]:
        """Награды Twitch Drops из инвентаря аккаунта (включая готовые к получению)."""
        data = await self._gql_persisted(
            "Inventory",
            Q_DROP_INVENTORY,
            {"fetchRewardCampaigns": True},
            DROP_INVENTORY_HASH,
        )
        current = data.get("currentUser")
        if not isinstance(current, dict):
            return []
        inventory = current.get("inventory")
        if not isinstance(inventory, dict):
            return []
        campaigns = inventory.get("dropCampaignsInProgress")
        if not isinstance(campaigns, list):
            return []

        def as_int(value: Any) -> int | None:
            return int(value) if isinstance(value, (int, float)) else None

        rewards: list[DropReward] = []
        for campaign in campaigns:
            if not isinstance(campaign, dict):
                continue
            campaign_name = str(campaign.get("name") or "")
            game = campaign.get("game") if isinstance(campaign.get("game"), dict) else {}
            game_name = str(game.get("name") or "")
            drops = campaign.get("timeBasedDrops")
            if not isinstance(drops, list):
                continue
            for drop in drops:
                if not isinstance(drop, dict):
                    continue
                self_edge = drop.get("self") if isinstance(drop.get("self"), dict) else {}
                rewards.append(
                    DropReward(
                        instance_id=str(self_edge.get("dropInstanceID") or ""),
                        drop_id=str(drop.get("id") or ""),
                        name=str(drop.get("name") or ""),
                        campaign=campaign_name,
                        game=game_name,
                        current_minutes=as_int(self_edge.get("currentMinutesWatched")),
                        required_minutes=as_int(drop.get("requiredMinutesWatched")),
                        claimed=bool(self_edge.get("isClaimed")),
                    )
                )
        return rewards

    async def claim_drop(self, drop_instance_id: str) -> DropClaimOutcome:
        data = await self._mutation_gql(
            "DropsPage_ClaimDropRewards",
            M_CLAIM_DROP,
            {"input": {"dropInstanceID": str(drop_instance_id)}},
            CLAIM_DROP_HASH,
        )
        node = data.get("claimDropRewards")
        if not isinstance(node, dict):
            return DropClaimOutcome(ok=False, error_code="EMPTY_RESPONSE")
        status = str(node.get("status") or "").upper()
        if status in _DROP_CLAIM_SUCCESS:
            return DropClaimOutcome(ok=True, status=status)
        return DropClaimOutcome(
            ok=False, status=status, error_code=status or "UNKNOWN_STATUS"
        )

    async def fetch_community_points(self, channel_id: str) -> PointsInfo | None:
        data = await self._gql(
            "CommunityPointsAvailableClaim", Q_COMMUNITY_POINTS, {"channelID": str(channel_id)}
        )
        node = data.get("community")
        if not isinstance(node, dict):
            return None
        channel = node.get("channel") if isinstance(node.get("channel"), dict) else {}
        login = node.get("login") or channel.get("login")
        self_node = channel.get("self") if isinstance(channel.get("self"), dict) else None
        points = self_node.get("communityPoints") if isinstance(self_node, dict) else None
        if not isinstance(points, dict):
            return PointsInfo(
                channel_id=str(channel_id),
                channel_login=str(login) if login else None,
                balance=None,
                available_claim_id=None,
                available=False,
            )
        balance_raw = points.get("balance")
        balance = int(balance_raw) if isinstance(balance_raw, (int, float)) else None
        claim = points.get("availableClaim") if isinstance(points.get("availableClaim"), dict) else None
        claim_id = str(claim["id"]) if claim and claim.get("id") else None
        multipliers = points.get("activeMultipliers")
        subscribed: bool | None = None
        if isinstance(multipliers, list):
            subscribed = any(
                isinstance(item, dict)
                and str(item.get("reasonCode") or "").upper() in _SUBSCRIPTION_REASONS
                for item in multipliers
            )
        return PointsInfo(
            channel_id=str(channel_id),
            channel_login=str(login) if login else None,
            balance=balance,
            available_claim_id=claim_id,
            available=True,
            subscribed=subscribed,
        )

    async def claim_channel_points(self, channel_id: str, claim_id: str) -> ClaimOutcome:
        variables = {"input": {"channelID": str(channel_id), "claimID": str(claim_id)}}
        data = await self._mutation_gql(
            "ClaimCommunityPoints",
            M_CLAIM_POINTS,
            variables,
            CLAIM_POINTS_HASH,
        )
        node = data.get("claimCommunityPoints")
        if not isinstance(node, dict):
            raise GraphQLError("ClaimCommunityPoints", "пустой ответ claimCommunityPoints")
        err = node.get("error")
        if isinstance(err, dict) and err.get("code"):
            return ClaimOutcome(ok=False, error_code=str(err["code"]), claim_id=str(claim_id))

        claim = node.get("claim") if isinstance(node.get("claim"), dict) else {}
        multipliers = claim.get("multipliers") if isinstance(claim.get("multipliers"), list) else []
        total = claim.get("pointsEarnedTotal")
        baseline = claim.get("pointsEarnedBaseline")
        current = node.get("currentPoints")
        return ClaimOutcome(
            ok=True,
            claim_id=str(claim.get("id") or claim_id),
            points_earned_total=int(total) if isinstance(total, (int, float)) else None,
            points_earned_baseline=int(baseline) if isinstance(baseline, (int, float)) else None,
            current_points=int(current) if isinstance(current, (int, float)) else None,
            multipliers=[m for m in multipliers if isinstance(m, dict)],
        )

    async def fetch_playback_token(self, login: str) -> dict[str, Any] | None:
        data = await self._gql(
            "PlaybackAccessToken",
            Q_PLAYBACK_TOKEN,
            {"login": login, "playerType": "site", "platform": "web"},
        )
        node = data.get("streamPlaybackAccessToken")
        if not isinstance(node, dict) or not node.get("value"):
            return None
        return node

    async def send_spade_events(self, events: list[dict[str, Any]]) -> int:
        blob = encode_spade_events(events)
        data = await self._gql(
            "SendEvents",
            M_SEND_EVENTS,
            {"input": {"data": blob, "repository": "twilight", "encoding": "GZIP_B64"}},
        )
        node = data.get("sendSpadeEvents")
        status = node.get("statusCode") if isinstance(node, dict) else None
        if not isinstance(status, int) or not (200 <= status < 300):
            raise SpadeError(f"sendSpadeEvents вернул неожиданный статус: {status!r}")
        return status

    async def make_prediction(
        self, event_id: str, outcome_id: str, points: int
    ) -> PredictionOutcome:
        """Ставка баллами на исход прогноза канала."""
        variables = {
            "input": {
                "eventID": str(event_id),
                "outcomeID": str(outcome_id),
                "points": int(points),
                "transactionID": secrets.token_hex(16),
            }
        }
        data = await self._mutation_gql(
            "MakePrediction",
            M_MAKE_PREDICTION,
            variables,
            MAKE_PREDICTION_HASH,
        )
        node = data.get("makePrediction")
        if not isinstance(node, dict):
            raise GraphQLError("MakePrediction", "пустой ответ makePrediction")
        error = node.get("error")
        if isinstance(error, dict) and error.get("code"):
            return PredictionOutcome(
                ok=False,
                error_code=str(error["code"]),
                event_id=str(event_id),
                outcome_id=str(outcome_id),
                points=int(points),
            )
        return PredictionOutcome(
            ok=True,
            event_id=str(event_id),
            outcome_id=str(outcome_id),
            points=int(points),
        )

    async def join_raid(self, raid_id: str) -> RaidOutcome:
        """Присоединение к рейду стримера (награда начисляется на канале назначения)."""
        variables = {"input": {"raidID": str(raid_id)}}
        data = await self._mutation_gql(
            "JoinRaid",
            M_JOIN_RAID,
            variables,
            JOIN_RAID_HASH,
        )
        node = data.get("joinRaid")
        if not isinstance(node, dict):
            raise GraphQLError("JoinRaid", "пустой ответ joinRaid")
        joined_id = str(node.get("raidID") or "")
        if not joined_id:
            return RaidOutcome(ok=False, raid_id=str(raid_id), error_code="NO_RAID_ID")
        return RaidOutcome(ok=True, raid_id=str(raid_id), joined_id=joined_id)


async def check_account(
    token: str,
    *,
    client_id: str = DEFAULT_CLIENT_ID,
    proxy: str = "",
    language: str = "en",
) -> dict[str, str]:
    """Проверяет OAuth-токен (и заодно прокси) без сохранения состояния."""
    state = new_session_state()
    client = TwitchGQL(
        ClientOptions(token=token, client_id=client_id, proxy=proxy, language=language),
        state,
        state_dir=None,
        label="check",
    )
    try:
        await client.open()
        return await client.fetch_current_user()
    finally:
        await client.close()


__all__ = [
    "AuthError",
    "ChannelInfo",
    "ClaimOutcome",
    "ClientOptions",
    "FALLBACK_CLIENT_VERSION",
    "GQL_URL",
    "GraphQLError",
    "INTEGRITY_URL",
    "IntegrityChallengeError",
    "JOIN_RAID_HASH",
    "M_CLAIM_POINTS",
    "M_JOIN_RAID",
    "M_SEND_EVENTS",
    "PointsInfo",
    "Q_COMMUNITY_POINTS",
    "Q_CURRENT_USER",
    "Q_PLAYBACK_TOKEN",
    "RaidOutcome",
    "RateLimitError",
    "SpadeError",
    "TwitchError",
    "TwitchGQL",
    "check_account",
]
