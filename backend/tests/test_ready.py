"""GET /ready hazırlık kontrolü testleri (K3 · görev 3.13 / Kapı 3)."""

import asyncio
import logging
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app, check_db_ready, db_ready_dep, get_ready_clock
from app.market.provider import QuoteStore, get_quote_store
from app.orders.quotes import Quote
from tests.fake_clock import FakeClock

NOW = datetime(2026, 10, 18, 12, 0, 0, tzinfo=UTC)
SYMBOLS = [
    "BTCUSDT",
    "ETHUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "SOLUSDT",
    "DOGEUSDT",
    "TRXUSDT",
    "ADAUSDT",
    "LINKUSDT",
    "LTCUSDT",
    "AVAXUSDT",
    "NEARUSDT",
]


def _make_quote(symbol: str, received_at: datetime = NOW) -> Quote:
    return Quote(
        symbol=symbol,
        bid=Decimal("100.00"),
        ask=Decimal("101.00"),
        bid_qty=Decimal("10"),
        ask_qty=Decimal("10"),
        received_at=received_at,
    )


@pytest.mark.asyncio
async def test_ready_returns_200_healthy_with_all_symbols_open():
    store = QuoteStore()
    for sym in SYMBOLS:
        store.update(_make_quote(sym, NOW))
    clock = FakeClock(NOW)

    app.dependency_overrides[get_quote_store] = lambda: store
    app.dependency_overrides[get_ready_clock] = lambda: clock
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/ready")
        assert resp.status_code == 200
        assert resp.json() == {"db": "ok", "market": "HEALTHY", "symbols_open": 12}
    finally:
        app.dependency_overrides.pop(get_quote_store, None)
        app.dependency_overrides.pop(get_ready_clock, None)


@pytest.mark.asyncio
async def test_ready_returns_200_with_partial_symbols_and_down_when_stale():
    store = QuoteStore()
    store.update(_make_quote("BTCUSDT", NOW))
    store.update(_make_quote("ETHUSDT", NOW))
    clock = FakeClock(NOW)

    app.dependency_overrides[get_quote_store] = lambda: store
    app.dependency_overrides[get_ready_clock] = lambda: clock
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r1 = await client.get("/ready")
            assert r1.status_code == 200
            assert r1.json() == {"db": "ok", "market": "HEALTHY", "symbols_open": 2}

            # 6 saniye sonra tüm fiyatlar bayatlar → market DOWN, symbols_open 0 (DB hâlâ ok)
            clock.advance(6)
            r2 = await client.get("/ready")
            assert r2.status_code == 200
            assert r2.json() == {"db": "ok", "market": "DOWN", "symbols_open": 0}
    finally:
        app.dependency_overrides.pop(get_quote_store, None)
        app.dependency_overrides.pop(get_ready_clock, None)


@pytest.mark.asyncio
async def test_ready_returns_503_when_db_is_unavailable():
    store = QuoteStore()
    store.update(_make_quote("BTCUSDT", NOW))
    clock = FakeClock(NOW)

    app.dependency_overrides[db_ready_dep] = lambda: False
    app.dependency_overrides[get_quote_store] = lambda: store
    app.dependency_overrides[get_ready_clock] = lambda: clock
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/ready")
        assert resp.status_code == 503
        assert resp.json() == {"db": "down", "market": "HEALTHY", "symbols_open": 1}
    finally:
        app.dependency_overrides.pop(db_ready_dep, None)
        app.dependency_overrides.pop(get_quote_store, None)
        app.dependency_overrides.pop(get_ready_clock, None)


def test_ready_openapi_has_no_parameters():
    """/ready endpoint'i dışarıya timeout vb. query parametresi açmamalı."""
    app.openapi_schema = None
    schema = app.openapi()
    ready_get = schema["paths"]["/ready"]["get"]
    assert not ready_get.get("parameters")


@pytest.mark.asyncio
async def test_check_db_ready_times_out_and_logs_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """DB yanıt vermezse check_db_ready zaman aşımında False döner ve uyarı loglar."""

    async def hanging_ping() -> None:
        await asyncio.sleep(10)

    monkeypatch.setattr("app.main._ping_db", hanging_ping)
    with caplog.at_level(logging.WARNING, logger="app.ready"):
        ok = await check_db_ready(timeout=0.05)

    assert ok is False
    assert any("/ready veritabanı kontrolü başarısız" in r.message for r in caplog.records)
