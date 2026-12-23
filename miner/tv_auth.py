"""Вход в Twitch через TV-клиент (OAuth device code flow).

Повторяет способ авторизации референсного майнера rdavydov: приложение
получает код устройства на ``id.twitch.tv/oauth2/device``, пользователь вводит
его на ``twitch.tv/activate``, после чего Twitch выдаёт OAuth-токен TV-клиента.
Такой токен работает с ``Client-Id`` TV-клиента и не вызывает integrity-check
при получении бонусов и ставок в прогнозах.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable

import aiohttp

from .constants import TV_CLIENT_ID
from .net import create_http_session, request_proxy

logger = logging.getLogger(__name__)

DEVICE_URL = "https://id.twitch.tv/oauth2/device"
TOKEN_URL = "https://id.twitch.tv/oauth2/token"
SCOPES = (
    "channel_read chat:read user_blocks_edit "
    "user_blocks_read user_follows_edit user_read"
)
DEVICE_UA = (
    "Dalvik/2.1.0 (Linux; U; Android 7.1; Smart Box C1) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/108.0.0.0 Safari/537.36"
)


class DeviceAuthError(RuntimeError):
    """Не удалось войти через TV-клиент."""


@dataclass(frozen=True)
class DeviceCode:
    device_code: str
    user_code: str
    verification_uri: str
    expires_in: int
    interval: int


def _oauth_headers(device_id: str = "") -> dict[str, str]:
    headers = {
        "Accept": "application/json",
        "Accept-Language": "en-US",
        "Cache-Control": "no-cache",
        "Client-Id": TV_CLIENT_ID,
        "Origin": "https://android.tv.twitch.tv",
        "Pragma": "no-cache",
        "Referer": "https://android.tv.twitch.tv/",
        "User-Agent": DEVICE_UA,
    }
    if device_id:
        headers["X-Device-Id"] = device_id
    return headers


def parse_device_code(body: Any) -> DeviceCode:
    if not isinstance(body, dict):
        raise DeviceAuthError("Twitch вернул неожиданный ответ при запросе кода.")
    device_code = str(body.get("device_code") or "")
    user_code = str(body.get("user_code") or "")
    if not device_code or not user_code:
        raise DeviceAuthError(f"Twitch не выдал код устройства: {str(body)[:200]}")
    return DeviceCode(
        device_code=device_code,
        user_code=user_code,
        verification_uri=str(body.get("verification_uri") or "https://www.twitch.tv/activate"),
        expires_in=int(body.get("expires_in") or 1800),
        interval=int(body.get("interval") or 5),
    )


async def _request_device_code(
    session: aiohttp.ClientSession, *, device_id: str, proxy: str
) -> DeviceCode:
    try:
        async with session.post(
            DEVICE_URL,
            data={"client_id": TV_CLIENT_ID, "scopes": SCOPES},
            headers=_oauth_headers(device_id),
            proxy=request_proxy(proxy),
            timeout=aiohttp.ClientTimeout(total=30.0),
        ) as resp:
            status = resp.status
            text = await resp.text()
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
        raise DeviceAuthError(f"Не удалось связаться с Twitch: {exc}") from exc
    if status != 200:
        raise DeviceAuthError(f"Twitch не выдал код устройства (HTTP {status}): {text[:200]}")
    try:
        body = json.loads(text)
    except ValueError as exc:
        raise DeviceAuthError("Twitch вернул не-JSON при запросе кода устройства.") from exc
    return parse_device_code(body)


async def _sleep_or_stop(
    seconds: float, should_stop: Callable[[], bool] | None
) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if should_stop is not None and should_stop():
            return False
        await asyncio.sleep(min(0.5, max(0.0, end - time.monotonic())))
    return True


async def _wait_for_token(
    session: aiohttp.ClientSession,
    device: DeviceCode,
    *,
    device_id: str,
    proxy: str,
    should_stop: Callable[[], bool] | None,
    on_status: Callable[[str], None] | None,
) -> dict[str, Any]:
    deadline = time.monotonic() + max(60, int(device.expires_in))
    interval = float(max(2, int(device.interval)))
    while time.monotonic() < deadline:
        if not await _sleep_or_stop(interval, should_stop):
            raise DeviceAuthError("Вход отменён.")
        if should_stop is not None and should_stop():
            raise DeviceAuthError("Вход отменён.")
        try:
            async with session.post(
                TOKEN_URL,
                data={
                    "client_id": TV_CLIENT_ID,
                    "device_code": device.device_code,
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                },
                headers=_oauth_headers(device_id),
                proxy=request_proxy(proxy),
                timeout=aiohttp.ClientTimeout(total=30.0),
            ) as resp:
                status = resp.status
                text = await resp.text()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            logger.debug("TV device flow: нет связи с Twitch (%s); пробую снова", exc)
            if on_status is not None:
                on_status("Нет связи с Twitch, пробую снова…")
            continue

        try:
            body = json.loads(text)
        except ValueError:
            body = None
        if status == 200 and isinstance(body, dict) and body.get("access_token"):
            return body

        if isinstance(body, dict):
            message = str(body.get("message") or body.get("error") or text[:200])
        else:
            message = text[:200]
        lowered = message.lower()
        if "pending" in lowered:
            if on_status is not None:
                on_status("Ожидаю подтверждения на twitch.tv/activate…")
            continue
        if "slow_down" in lowered or "slow down" in lowered:
            interval += 5.0
            continue
        if "expired" in lowered:
            raise DeviceAuthError("Код истёк. Запросите новый код.")
        if "denied" in lowered or "cancel" in lowered:
            raise DeviceAuthError("Вход отменён на стороне Twitch.")
        raise DeviceAuthError(f"Twitch отклонил вход: {message}")
    raise DeviceAuthError("Код истёк — запросите новый.")


async def run_device_login(
    *,
    device_id: str = "",
    proxy: str = "",
    on_code: Callable[[DeviceCode], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_status: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Полный вход: запрос кода → ожидание подтверждения → токен TV-клиента."""
    session = await create_http_session(proxy)
    try:
        device = await _request_device_code(session, device_id=device_id, proxy=proxy)
        if on_code is not None:
            on_code(device)
        if on_status is not None:
            on_status("Ожидаю подтверждения на twitch.tv/activate…")
        return await _wait_for_token(
            session,
            device,
            device_id=device_id,
            proxy=proxy,
            should_stop=should_stop,
            on_status=on_status,
        )
    finally:
        await session.close()


__all__ = [
    "DEVICE_UA",
    "DEVICE_URL",
    "DeviceAuthError",
    "DeviceCode",
    "SCOPES",
    "TOKEN_URL",
    "parse_device_code",
    "run_device_login",
]
