"""Portföy tek tutarlı anlık görüntü okuması testleri (K3 · Issue #97).

`build_portfolio` fonksiyonunun nakit, gerçekleşmiş K/Z ve açık pozisyonları tek SQL SELECT
sorgusuyla okuyarak READ COMMITTED altında eşzamanlı emirlerle yırtık okuma (torn read)
üretmediğini doğrular.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import event
from sqlalchemy.exc import NoResultFound

from app.db import SessionLocal, engine
from app.market.provider import QuoteStore
from app.money import q8
from app.orders.service import OrderRequest, execute_order
from app.portfolio.service import build_portfolio
from tests.fake_clock import FakeClock

NOW = datetime(2026, 10, 18, 12, 0, 0, tzinfo=UTC)


async def _run_counted_portfolio(user_id, quotes):
    executed_sql: list[str] = []

    def _on_execute(_conn, _cursor, statement, _params, _context, _executemany):
        executed_sql.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", _on_execute)
    try:
        async with SessionLocal() as session:
            pf = await build_portfolio(session, user_id, QuoteStore(), quotes, FakeClock(NOW))
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _on_execute)
    return pf, executed_sql


@pytest.mark.asyncio
async def test_build_portfolio_executes_single_sql_query(user_id, quotes):
    """Pozisyonsuz, çoklu açık pozisyonlu + kısmi satışlı ve tam kapanışlı durumlarda
    tam 1 SQL SELECT atılır ve realized_pnl doğru döner."""
    # 1) Pozisyonsuz hesap → tam 1 SQL
    pf0, sql0 = await _run_counted_portfolio(user_id, quotes)
    assert len(sql0) == 1
    assert pf0.cash == "10000.00000000"
    assert pf0.realized_pnl == "0.00000000"
    assert pf0.positions == []

    # 2) İki sembolde alım + BTC'de kısmi satış (bid 102000 → kârlı)
    quotes.set("BTCUSDT", bid="100000", ask="100010")
    quotes.set("ETHUSDT", bid="3000", ask="3001")
    for sym, side, qty in (("BTCUSDT", "BUY", "0.02"), ("ETHUSDT", "BUY", "1.0")):
        async with SessionLocal() as session:
            await execute_order(
                session, user_id, OrderRequest(uuid.uuid4(), sym, side, Decimal(qty)), quotes
            )
    quotes.set("BTCUSDT", bid="102000", ask="102010")
    async with SessionLocal() as session:
        await execute_order(
            session, user_id, OrderRequest(uuid.uuid4(), "BTCUSDT", "SELL", Decimal("0.01")), quotes
        )

    pf1, sql1 = await _run_counted_portfolio(user_id, quotes)
    assert len(sql1) == 1
    assert [p.symbol for p in pf1.positions] == ["BTCUSDT", "ETHUSDT"]
    # 0.01 BTC alış maliyeti = 1001.1001; satış neti = 1020 - 1.02 = 1018.98 → K/Z = 17.8799
    assert pf1.realized_pnl == "17.87990000"


@pytest.mark.asyncio
async def test_build_portfolio_after_full_close_keeps_account_and_realized_pnl(user_id, quotes):
    """Tüm pozisyonlar kapatılınca (positions tablosunda quantity=0 satırı kalınca)
    LEFT OUTER JOIN hesabı düşürmez; positions=[] ve gerçekleşmiş K/Z doğru döner."""
    quotes.set("BTCUSDT", bid="100000", ask="100010")
    async with SessionLocal() as session:
        await execute_order(
            session, user_id, OrderRequest(uuid.uuid4(), "BTCUSDT", "BUY", Decimal("0.01")), quotes
        )
    quotes.set("BTCUSDT", bid="101000", ask="101010")
    async with SessionLocal() as session:
        await execute_order(
            session, user_id, OrderRequest(uuid.uuid4(), "BTCUSDT", "SELL", Decimal("0.01")), quotes
        )

    pf, sql = await _run_counted_portfolio(user_id, quotes)
    assert len(sql) == 1
    assert pf.positions == []
    assert pf.realized_pnl == "7.88990000"
    assert pf.unrealized_pnl == "0.00000000"
    assert pf.cash == pf.equity == "10007.88990000"


@pytest.mark.asyncio
async def test_build_portfolio_raises_no_result_found_for_unknown_user(quotes):
    """Olmayan user_id için NoResultFound fırlatılır."""
    async with SessionLocal() as session:
        with pytest.raises(NoResultFound):
            await build_portfolio(
                session, uuid.uuid4(), QuoteStore(), quotes, FakeClock(NOW)
            )


@pytest.mark.asyncio
async def test_build_portfolio_never_observes_torn_read_during_concurrent_orders(user_id, quotes):
    """Eşzamanlı alım/satım emirleri commit olurken yapılan her portföy okumasında
    nakit + Σ(cost_basis) − gerçekleşmiş K/Z == 10000 değişmezi korunmalıdır."""
    stop = asyncio.Event()
    writer_started = asyncio.Event()
    reads_during_writes = 0

    async def writer():
        writer_started.set()
        try:
            for i in range(6):
                side = "BUY" if i % 2 == 0 else "SELL"
                async with SessionLocal() as session:
                    await execute_order(
                        session,
                        user_id,
                        OrderRequest(uuid.uuid4(), "BTCUSDT", side, Decimal("0.01")),
                        quotes,
                    )
        finally:
            stop.set()

    async def reader():
        nonlocal reads_during_writes
        await writer_started.wait()
        while not stop.is_set():
            async with SessionLocal() as session:
                pf = await build_portfolio(session, user_id, QuoteStore(), quotes, FakeClock(NOW))
            reads_during_writes += 1
            cash = Decimal(pf.cash)
            realized = Decimal(pf.realized_pnl)
            # unrealized_pnl = market_value - cost_basis ⇒ cost_basis = market_value - unrealized
            total_cost = sum(
                (Decimal(p.market_value) - Decimal(p.unrealized_pnl) for p in pf.positions),
                Decimal("0"),
            )
            assert q8(cash + total_cost - realized) == Decimal("10000.00000000")
            await asyncio.sleep(0)

    async with asyncio.TaskGroup() as tg:
        tg.create_task(writer())
        tg.create_task(reader())

    assert reads_during_writes >= 1
