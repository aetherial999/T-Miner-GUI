from __future__ import annotations

import asyncio
import ssl

import pytest

from miner import net


def test_ssl_context_loads_certifi_ca_bundle(monkeypatch: pytest.MonkeyPatch) -> None:
    net.create_ssl_context.cache_clear()

    def fail_default_certs(self, purpose=ssl.Purpose.SERVER_AUTH) -> None:
        raise ssl.SSLError("system certificate store is unavailable")

    monkeypatch.setattr(ssl.SSLContext, "load_default_certs", fail_default_certs)
    try:
        context = net.create_ssl_context()
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname is True
        # certifi содержит более сотни корневых сертификатов; контекст должен
        # оставаться рабочим, даже если системное хранилище недоступно.
        assert context.cert_store_stats()["x509_ca"] >= 50
    finally:
        net.create_ssl_context.cache_clear()


def test_ssl_context_is_cached() -> None:
    net.create_ssl_context.cache_clear()
    try:
        assert net.create_ssl_context() is net.create_ssl_context()
    finally:
        net.create_ssl_context.cache_clear()


def test_http_session_uses_certifi_ssl_context() -> None:
    async def run() -> None:
        context = net.create_ssl_context()
        session = await net.create_http_session()
        try:
            assert session.connector._ssl is context
        finally:
            await session.close()

    asyncio.run(run())


@pytest.mark.skipif(net._SocksProxyConnector is None, reason="aiohttp-socks is not installed")
def test_socks_session_uses_certifi_ssl_context() -> None:
    async def run() -> None:
        context = net.create_ssl_context()
        session = await net.create_http_session("socks5://127.0.0.1:1080")
        try:
            assert session.connector._ssl is context
        finally:
            await session.close()

    asyncio.run(run())
