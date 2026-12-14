"""Portföy anlık görüntüleri ve GET /portfolio/history testleri (K3 · görev 3.11)."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event

from app.db import SessionLocal, engine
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


async def test_snapshot_reads_accounts_and_positions_in_single_select(
    client, assets, market, clock
):
    """Nakit ve pozisyonlar tek SELECT sorgusuyla (LEFT OUTER JOIN) okunur."""
    await login(client)
    market.set("BTCUSDT", bid="100000", ask="100010")
    await order(client, "BUY", "0.05")

    select_stmts: list[str] = []

    def _on_execute(_conn, _cursor, statement, _params, _context, _executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            select_stmts.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", _on_execute)
    try:
        async with SessionLocal() as session:
            written = await take_portfolio_snapshots(session, market, clock)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _on_execute)

    assert written == 1
    assert len(select_stmts) == 1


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

    r_cash = await client.get("/portfolio/history?range=1d")
    assert r_cash.status_code == 200
    assert r_cash.json() == [{"taken_at": iso_utc(BASE_TIME), "equity": "10000.00000000"}]

    await client.post("/auth/logout")
    await client.post(
        "/auth/login", json={"email": "pozisyonlu@example.com", "password": PASSWORD}
    )
    r_pos = await client.get("/portfolio/history?range=1d")
    assert r_pos.status_code == 200
    assert r_pos.json() == []


async def test_portfolio_history_filters_by_range_and_sorts_mixed_inserts(
    client, assets, market, clock
):
    """Kayıtlar karışık sırada eklense bile artan taken_at sırasıyla döner ve aralığa göre
    filtrelenir."""
    await login(client)

    # Bilerek karışık sırada ekle: önce -15 dk, sonra -2 gün, sonra -2 saat
    for offset in (timedelta(minutes=15), timedelta(days=2), timedelta(hours=2)):
        clock.set(BASE_TIME - offset)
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


async def test_portfolio_history_downsamples_7d_and_30d_with_date_bin(
    client, assets, market, clock
):
    """7d aralığı 10 dakikalık, 30d aralığı 1 saatlik dilimlerde en güncel noktayı döner."""
    await login(client)
    # Aynı 10 dk dilimi içinde 3 kayıt (10:01, 10:04, 10:08) + ayrı 10 dk dilimi (10:15)
    # + ayrı saat dilimi (11:05)
    base = datetime(2026, 10, 18, 10, 0, 0, tzinfo=UTC)
    times = [
        base + timedelta(minutes=1),
        base + timedelta(minutes=4),
        base + timedelta(minutes=8),
        base + timedelta(minutes=15),
        base + timedelta(hours=1, minutes=5),
    ]
    for ts in times:
        clock.set(ts)
        async with SessionLocal() as session:
            await take_portfolio_snapshots(session, market, clock)

    clock.set(base + timedelta(hours=2))

    # 1d seyreltme yok → tüm 5 nokta
    r_1d = await client.get("/portfolio/history?range=1d")
    assert len(r_1d.json()) == 5

    # 7d → 10 dk dilimleri: 10:00-10:10 (en güncel 10:08), 10:10-10:20 (10:15), 11:00-11:10 (11:05)
    r_7d = await client.get("/portfolio/history?range=7d")
    assert [p["taken_at"] for p in r_7d.json()] == [
        iso_utc(base + timedelta(minutes=8)),
        iso_utc(base + timedelta(minutes=15)),
        iso_utc(base + timedelta(hours=1, minutes=5)),
    ]

    # 30d → 1 saat dilimleri: 10:00-11:00 (en güncel 10:15), 11:00-12:00 (11:05)
    r_30d = await client.get("/portfolio/history?range=30d")
    assert [p["taken_at"] for p in r_30d.json()] == [
        iso_utc(base + timedelta(minutes=15)),
        iso_utc(base + timedelta(hours=1, minutes=5)),
    ]


async def test_portfolio_history_is_isolated_per_user(client, assets, market, clock):
    await login(client, "birinci@example.com")
    async with SessionLocal() as session:
        await take_portfolio_snapshots(session, market, clock)
    await client.post("/auth/logout")

    await login(client, "ikinci@example.com")
    r = await client.get("/portfolio/history?range=1d")
    assert r.status_code == 200
    assert r.json() == []


async def test_run_snapshot_loop_records_distinct_minutes_deterministically(
    client, assets, market, clock
):
    """Deterministik döngü testi: gerçek sleep yok; her tikte saat 60 sn ilerler."""
    await login(client)
    ticks_done = 0
    two_ticks_ready = asyncio.Event()

    async def fake_sleep(_seconds: float) -> None:
        nonlocal ticks_done
        if ticks_done >= 2:
            two_ticks_ready.set()
            await asyncio.Future()  # iptal edilene kadar bekle
        clock.advance(60)
        ticks_done += 1

    task = asyncio.create_task(
        run_snapshot_loop(
            quotes_factory=lambda: market,
            clock_factory=lambda: clock,
            session_factory=SessionLocal,
            interval_seconds=60.0,
            sleep_fn=fake_sleep,
        )
    )
    await asyncio.wait_for(two_ticks_ready.wait(), timeout=2.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    r = await client.get("/portfolio/history?range=1d")
    assert r.status_code == 200
    assert [p["taken_at"] for p in r.json()] == [
        iso_utc(BASE_TIME + timedelta(minutes=1)),
        iso_utc(BASE_TIME + timedelta(minutes=2)),
    ]
