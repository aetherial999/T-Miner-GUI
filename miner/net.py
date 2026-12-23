"""Создание HTTP-сессий с поддержкой HTTP(S) и SOCKS-прокси."""

from __future__ import annotations

import asyncio
import errno
import logging
import socket
import ssl
from functools import lru_cache
from typing import Any

import aiohttp
import certifi

from .constants import BROWSER_UA

logger = logging.getLogger(__name__)

try:  # необязательная зависимость: без неё работают только HTTP(S)-прокси
    from aiohttp_socks import ProxyConnector as _SocksProxyConnector
except ImportError:  # pragma: no cover - зависит от окружения
    _SocksProxyConnector = None  # type: ignore[assignment]

_SOCKS_SCHEMES = ("socks4://", "socks5://", "socks5h://")

_NETWORK_WINERRORS = {
    10050: "сеть недоступна",
    10051: "сеть недоступна",
    10052: "соединение потеряно",
    10053: "соединение прервано",
    10054: "соединение сброшено",
    10060: "таймаут подключения",
    10061: "подключение отклонено",
    10064: "подключение отклонено",
    10065: "хост недоступен",
    11001: "не удалось найти сервер",
    11002: "не удалось найти сервер",
}
_NETWORK_ERRNOS = {
    errno.ECONNRESET,
    errno.ECONNREFUSED,
    errno.ECONNABORTED,
    errno.ETIMEDOUT,
    errno.ENETUNREACH,
    errno.EHOSTUNREACH,
    errno.ENETDOWN,
    errno.EPIPE,
}


def is_network_error(exc: BaseException | None) -> bool:
    """True для сетевых сбоев (включая обёрнутые в TwitchError/IntegrityChallengeError)."""
    seen: set[int] = set()
    current = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(
            current,
            (
                ConnectionError,
                TimeoutError,
                asyncio.TimeoutError,
                aiohttp.ClientError,
                socket.gaierror,
            ),
        ):
            return True
        winerror = getattr(current, "winerror", None)
        if isinstance(winerror, int) and winerror in _NETWORK_WINERRORS:
            return True
        if isinstance(current, OSError) and getattr(current, "errno", None) in _NETWORK_ERRNOS:
            return True
        current = current.__cause__ or current.__context__
    return False


def network_error_label(exc: BaseException | None) -> str:
    """Короткая человекочитаемая причина сетевой ошибки для журнала."""
    seen: set[int] = set()
    current = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        winerror = getattr(current, "winerror", None)
        if isinstance(winerror, int) and winerror in _NETWORK_WINERRORS:
            return _NETWORK_WINERRORS[winerror]
        if isinstance(current, ConnectionResetError):
            return "соединение сброшено"
        if isinstance(current, ConnectionRefusedError):
            return "подключение отклонено"
        if isinstance(current, (TimeoutError, asyncio.TimeoutError)):
            return "таймаут подключения"
        if isinstance(current, socket.gaierror):
            return "не удалось найти сервер"
        if isinstance(current, aiohttp.ServerDisconnectedError):
            return "сервер разорвал соединение"
        if isinstance(current, aiohttp.ClientConnectorError):
            return "не удалось подключиться"
        current = current.__cause__ or current.__context__
    return "сетевая ошибка"


def is_socks_proxy(proxy: str) -> bool:
    return bool(proxy) and proxy.lower().startswith(_SOCKS_SCHEMES)


def request_proxy(proxy: str) -> str | None:
    """Прокси для отдельного запроса (SOCKS задаётся коннектором сессии)."""
    if not proxy or is_socks_proxy(proxy):
        return None
    return proxy


def proxy_supported(proxy: str) -> bool:
    return not is_socks_proxy(proxy) or _SocksProxyConnector is not None


@lru_cache(maxsize=1)
def create_ssl_context() -> ssl.SSLContext:
    """SSL-контекст с встроенным набором CA (certifi) и системными корнями.

    В чистой Windows Sandbox или на системе с устаревшим хранилищем корневых
    сертификатов стандартный ``ssl.create_default_context()`` может не доверять
    цепочке Twitch (``unable to get local issuer certificate``). Поэтому сначала
    загружаем проверенный набор CA из certifi, а затем добавляем системные
    сертификаты — они нужны для корпоративных прокси и частных центров
    сертификации.
    """
    context = ssl.create_default_context(cafile=certifi.where())
    try:
        context.load_default_certs()
    except Exception:  # noqa: BLE001 - certifi уже загружен, работаем с ним
        logger.debug("Не удалось загрузить системные CA-сертификаты", exc_info=True)
    context.set_alpn_protocols(("http/1.1",))
    return context


async def create_http_session(proxy: str = "", *, limit: int = 20) -> aiohttp.ClientSession:
    timeout = aiohttp.ClientTimeout(total=35.0, connect=15.0, sock_read=30.0)
    ssl_context = create_ssl_context()
    if proxy and is_socks_proxy(proxy):
        if _SocksProxyConnector is None:
            raise RuntimeError(
                "Для SOCKS-прокси установите пакет aiohttp-socks (pip install aiohttp-socks)."
            )
        connector: aiohttp.BaseConnector = _SocksProxyConnector.from_url(
            proxy, limit=limit, ttl_dns_cache=300, ssl=ssl_context
        )
        logger.debug("HTTP-сессия через SOCKS-прокси %s", _safe_proxy(proxy))
    else:
        connector = aiohttp.TCPConnector(
            limit=limit,
            ttl_dns_cache=300,
            enable_cleanup_closed=True,
            ssl=ssl_context,
        )
    return aiohttp.ClientSession(
        timeout=timeout,
        connector=connector,
        trust_env=False,
        headers={
            "User-Agent": BROWSER_UA,
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate",
        },
    )


def websocket_kwargs(proxy: str) -> dict[str, Any]:
    return {"proxy": request_proxy(proxy)}


def _safe_proxy(proxy: str) -> str:
    if "@" in proxy:
        scheme, _, rest = proxy.partition("://")
        host = rest.rsplit("@", 1)[-1]
        return f"{scheme}://***@{host}"
    return proxy


__all__ = [
    "create_http_session",
    "create_ssl_context",
    "is_network_error",
    "is_socks_proxy",
    "network_error_label",
    "proxy_supported",
    "request_proxy",
    "websocket_kwargs",
]
