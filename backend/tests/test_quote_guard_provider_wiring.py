"""QuoteGuard sağlayıcı bağlantısı testleri (K3 · Issue #176).

Sağlayıcı bağlantısı koptuğunda (is_connected=False), fiyatlar henüz 0 sn yaşında
(taze) olsa bile /ready, /markets ve emir yolunun 5 sn beklemeden ANINDA DOWN /
409 QUOTE_STALE döndüğü ve lifespan açılışında tek QuoteGuard örneğine sağlayıcının
bağlandığı doğrulanır.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings, get_settings
from app.main import app, db_ready_dep, get_ready_clock, lifespan
from app.market.candles import get_candle_store
from app.market.clock import FakeClock
from app.market.guard import configure_quote_guard, get_quote_guard, reset_quote_guard
from app.market.provider import QuoteStore, get_quote_store
from app.market.router import get_clock
from app.orders.quotes import Quote, QuoteStale, get_quote_source
from tests.conftest import count_rows

NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
PASSWORD = "guclu-sifre-123"


class _FakeProvider:
    def __init__(self, connected: bool = True) -> None:
        self.is_connected = connected


def _make_quote(symbol: str, received_at: datetime = NOW) -> Quote:
    return Quote(
        symbol=symbol,
        bid=Decimal("100000.00"),
        ask=Decimal("100010.00"),
        bid_qty=Decimal("10"),
        ask_qty=Decimal("10"),
        received_at=received_at,
    )


@pytest.mark.asyncio
async def test_disconnected_provider_immediately_closes_ready_markets_and_orders(client, assets):
    """provider.is_connected=False olunca 0 sn yaşlı taze fiyatla bile /ready anında DOWN,
    /markets tüm sembollerde tradeable=False ve POST /orders anında 409 QUOTE_STALE döner."""
    clock = FakeClock(NOW)
    store = QuoteStore()
    settings = get_settings()
    for sym in settings.symbol_list:
        store.update(_make_quote(sym, NOW))

    provider = _FakeProvider(connected=False)
    configure_quote_guard(
        store=store,
        clock=clock,
        stale_seconds=settings.quote_stale_seconds,
        symbols=settings.symbol_list,
        provider=provider,
        source=settings.market_source,
    )

    app.dependency_overrides[get_quote_store] = lambda: store
    app.dependency_overrides[get_clock] = lambda: clock
    app.dependency_overrides[get_ready_clock] = lambda: clock
    try:
        creds = {"email": "provider-down@example.com", "password": PASSWORD}
        assert (await client.post("/auth/register", json=creds)).status_code == 201
        assert (await client.post("/auth/login", json=creds)).status_code == 200

        # 1) Bağlantı kopuk (is_connected=False) ama fiyatlar 0 sn yaşında → ANINDA kapalı
        r_ready_down = await client.get("/ready")
        assert r_ready_down.status_code == 200
        assert r_ready_down.json() == {"db": "ok", "market": "DOWN", "symbols_open": 0}

        r_markets_down = await client.get("/markets")
        assert r_markets_down.status_code == 200
        assert all(item["tradeable"] is False for item in r_markets_down.json())

        with pytest.raises(QuoteStale):
            get_quote_source().get_tradeable_quote("BTCUSDT")

        rows_before = await count_rows()
        r_order_down = await client.post(
            "/orders",
            headers={"Idempotency-Key": str(uuid.uuid4())},
            json={"symbol": "BTCUSDT", "side": "BUY", "quantity": "0.01"},
        )
        assert r_order_down.status_code == 409
        assert r_order_down.json()["error"]["code"] == "QUOTE_STALE"
        assert await count_rows() == rows_before

        # 2) Bağlantı geri gelince (is_connected=True) → ANINDA tekrar açık
        provider.is_connected = True

        r_ready_up = await client.get("/ready")
        assert r_ready_up.status_code == 200
        assert r_ready_up.json() == {
            "db": "ok",
            "market": "HEALTHY",
            "symbols_open": len(settings.symbol_list),
        }

        r_markets_up = await client.get("/markets")
        assert r_markets_up.status_code == 200
        assert all(item["tradeable"] is True for item in r_markets_up.json())

        r_order_up = await client.post(
            "/orders",
            headers={"Idempotency-Key": str(uuid.uuid4())},
            json={"symbol": "BTCUSDT", "side": "BUY", "quantity": "0.01"},
        )
        assert r_order_up.status_code == 201
    finally:
        reset_quote_guard()
        app.dependency_overrides.pop(get_quote_store, None)
        app.dependency_overrides.pop(get_clock, None)
        app.dependency_overrides.pop(get_ready_clock, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["replay", "random"])
async def test_lifespan_configures_shared_quote_guard_with_active_provider(
    mode: str, monkeypatch: pytest.MonkeyPatch
):
    """Uygulama açılışında (lifespan) tek QuoteGuard örneği aktif provider ve source ile kurulur;
    kapanışta temizlenir."""
    quote_store = get_quote_store()
    candle_store = get_candle_store()
    quote_store.clear()
    candle_store.clear()
    reset_quote_guard()

    test_settings = Settings(
        database_url="postgresql+asyncpg://app:x@127.0.0.1:5432/none",
        secret_key="test-secret-key-at-least-32-characters-long",
        symbols="BTCUSDT,ETHUSDT",
        market_source=mode,
    )

    async def noop_sync_assets() -> int:
        return 0

    async def idle_loop() -> None:
        await asyncio.sleep(3600)

    monkeypatch.setattr("app.main.settings", test_settings)
    monkeypatch.setattr("app.main.sync_assets", noop_sync_assets)
    monkeypatch.setattr("app.main.run_snapshot_loop", idle_loop)
    monkeypatch.setattr("app.main.run_trigger_loop", idle_loop)

    try:
        async with lifespan(app):
            await asyncio.sleep(0)
            guard = get_quote_guard()
            assert guard is get_quote_source()
            assert guard.provider is not None
            assert guard.provider.is_connected is True
            assert guard.source == mode

            app.dependency_overrides[get_settings] = lambda: test_settings
            app.dependency_overrides[db_ready_dep] = lambda: True
            try:
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as http_client:
                    r_up = await http_client.get("/ready")
                    assert r_up.status_code == 200
                    assert r_up.json() == {"db": "ok", "market": "HEALTHY", "symbols_open": 2}

                    # Provider kopunca (is_connected=False) /ready beklemeden anında DOWN döner
                    guard.provider._connected = False
                    r_down = await http_client.get("/ready")
                    assert r_down.status_code == 200
                    assert r_down.json() == {"db": "ok", "market": "DOWN", "symbols_open": 0}
            finally:
                app.dependency_overrides.pop(get_settings, None)
                app.dependency_overrides.pop(db_ready_dep, None)

        # Lifespan çıkışında paylaşılan guard sıfırlanmış olmalı
        assert get_quote_guard().provider is None
    finally:
        reset_quote_guard()
        quote_store.set_on_update(None)
        quote_store.clear()
        candle_store.clear()
