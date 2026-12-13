"""Portföy anlık görüntüleri ve GET /portfolio/history testleri (K3 · görev 3.11)."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.db import SessionLocal
from app.main import app
from app.market.clock import iso_utc
from app.orders.quotes import NoMarketData, get_quote_source
from app.portfolio.router import get_portfolio_clock
from app.portfolio.snapshots import run_snapshot_loop, take_portfolio_snapshots
from tests.fake_clock import FakeClock

BASE_TIME = datetime(2026, 10, 18, 12, 0, 0, tzinfo=UTC)
PASSWORD = "guclu-sifre-123"


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(BASE_TIME)


@pytest.fixture
def market(quotes, clock):
    app.dependency_overrides[get_quote_source] = lambda: quotes
    app.dependency_overrides[get_portfolio_clock] = lambda: clock
    yield quotes
    app.dependency_overrides.pop(get_quote_source, None)
    app.dependency_overrides.pop(get_portfolio_clock, None)


async def login(client, email="ayse@example.com"):
    await client.post("/auth/register", json={"email": email, "password": PASSWORD})
    r = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200


async def order(client, side: str, quantity: str, symbol: str = "BTCUSDT"):
    r = await client.post(
        "/orders",
        headers={"Idempotency-Key": str(uuid.uuid4())},
        json={"symbol": symbol, "side": side, "quantity": quantity},
    )
    assert r.status_code == 201
    return r.json()


async def test_portfolio_history_requires_login(client):
    r = await client.get("/portfolio/history?range=1d")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "NOT_AUTHENTICATED"


async def test_portfolio_history_empty_for_new_user(client, assets, market):
    await login(client)
    r = await client.get("/portfolio/history?range=1d")
    assert r.status_code == 200
    assert r.json() == []


async def test_snapshot_records_equity_for_cash_and_open_positions(client, assets, market, clock):
    await login(client)

    # 1) İlk dakika: sadece nakit (10.000 USDT)
    async with SessionLocal() as session:
        assert await take_portfolio_snapshots(session, market, clock) == 1

    # 2) 0,05 BTC al @ ask 100.010, sonra bid 102.000'e çıksın
    market.set("BTCUSDT", bid="100000", ask="100010")
    await order(client, "BUY", "0.05")
    market.set("BTCUSDT", bid="102000", ask="102010")

    clock.advance(60)
    async with SessionLocal() as session:
        assert await take_portfolio_snapshots(session, market, clock) == 1

    # GET /portfolio ile aynı equity olmalı
    pf = (await client.get("/portfolio")).json()
    hist = (await client.get("/portfolio/history?range=1d")).json()

    assert hist == [
        {"taken_at": iso_utc(BASE_TIME), "equity": "10000.00000000"},
        {"taken_at": iso_utc(BASE_TIME + timedelta(minutes=1)), "equity": pf["equity"]},
    ]


async def test_snapshot_skips_account_when_position_quote_is_stale(client, assets, market, clock):
    """Açık pozisyonu olan hesapta fiyat bayatsa kayıt atlanır (değer uydurulmaz);
    sadece nakdi olan hesap yine de kaydedilir."""
    await login(client, "pozisyonlu@example.com")
    market.set("BTCUSDT", bid="100000", ask="100010")
    await order(client, "BUY", "0.01")
    await client.post("/auth/logout")

    await login(client, "nakit@example.com")

    # NoMarketData tüm sembollerde QuoteStale fırlatır
    async with SessionLocal() as session:
        written = await take_portfolio_snapshots(session, NoMarketData(), clock)
    assert written == 1  # sadece nakit@example.com kaydedildi

    # nakit@example.com kaydı var
    r_cash = await client.get("/portfolio/history?range=1d")
    assert r_cash.status_code == 200
    assert r_cash.json() == [{"taken_at": iso_utc(BASE_TIME), "equity": "10000.00000000"}]

    # pozisyonlu@example.com için bayat dakikada kayıt atlandı
    await client.post("/auth/logout")
    await client.post(
        "/auth/login", json={"email": "pozisyonlu@example.com", "password": PASSWORD}
    )
    r_pos = await client.get("/portfolio/history?range=1d")
    assert r_pos.status_code == 200
    assert r_pos.json() == []


async def test_portfolio_history_filters_by_range_and_orders_ascending(
    client, assets, market, clock
):
    await login(client)

    # T0 - 2 gün (1d dışında, 7d içinde)
    clock.set(BASE_TIME - timedelta(days=2))
    async with SessionLocal() as session:
        await take_portfolio_snapshots(session, market, clock)

    # T0 - 2 saat (1h dışında, 1d içinde)
    clock.set(BASE_TIME - timedelta(hours=2))
    async with SessionLocal() as session:
        await take_portfolio_snapshots(session, market, clock)

    # T0 - 15 dk (1h, 1d ve 7d içinde)
    clock.set(BASE_TIME - timedelta(minutes=15))
    async with SessionLocal() as session:
        await take_portfolio_snapshots(session, market, clock)

    clock.set(BASE_TIME)

    r_1h = await client.get("/portfolio/history?range=1h")
    assert r_1h.status_code == 200
    assert [p["taken_at"] for p in r_1h.json()] == [
        iso_utc(BASE_TIME - timedelta(minutes=15)),
    ]

    r_1d = await client.get("/portfolio/history?range=1d")
    assert r_1d.status_code == 200
    assert [p["taken_at"] for p in r_1d.json()] == [
        iso_utc(BASE_TIME - timedelta(hours=2)),
        iso_utc(BASE_TIME - timedelta(minutes=15)),
    ]

    r_7d = await client.get("/portfolio/history?range=7d")
    assert r_7d.status_code == 200
    assert [p["taken_at"] for p in r_7d.json()] == [
        iso_utc(BASE_TIME - timedelta(days=2)),
        iso_utc(BASE_TIME - timedelta(hours=2)),
        iso_utc(BASE_TIME - timedelta(minutes=15)),
    ]

    # Geçersiz aralık → 422
    r_bad = await client.get("/portfolio/history?range=99y")
    assert r_bad.status_code == 422


async def test_portfolio_history_is_isolated_per_user(client, assets, market, clock):
    await login(client, "birinci@example.com")
    async with SessionLocal() as session:
        await take_portfolio_snapshots(session, market, clock)
    await client.post("/auth/logout")

    await login(client, "ikinci@example.com")
    r = await client.get("/portfolio/history?range=1d")
    assert r.status_code == 200
    assert r.json() == []


async def test_run_snapshot_loop_records_and_stops_on_cancel(client, assets, market, clock):
    await login(client)
    task = asyncio.create_task(
        run_snapshot_loop(
            quotes_factory=lambda: market,
            clock_factory=lambda: clock,
            session_factory=SessionLocal,
            interval_seconds=0.02,
        )
    )
    await asyncio.sleep(0.08)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    r = await client.get("/portfolio/history?range=1d")
    assert r.status_code == 200
    assert len(r.json()) >= 1
