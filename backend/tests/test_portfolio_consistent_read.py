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

from app.db import SessionLocal, engine
from app.market.provider import QuoteStore
from app.money import mul, q8
from app.orders.service import OrderRequest, execute_order
from app.portfolio.service import build_portfolio
from tests.fake_clock import FakeClock

NOW = datetime(2026, 10, 18, 12, 0, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_build_portfolio_executes_single_sql_query(user_id, quotes):
    """Açık pozisyon yokken ve çoklu açık pozisyon + işlem varken tam 1 SELECT atılır."""
    executed_sql: list[str] = []

    def _on_execute(_conn, _cursor, statement, _params, _context, _executemany):
        executed_sql.append(statement)

    # 1) Pozisyonsuz hesap → tam 1 SQL
    event.listen(engine.sync_engine, "before_cursor_execute", _on_execute)
    try:
        async with SessionLocal() as session:
            pf0 = await build_portfolio(session, user_id, QuoteStore(), quotes, FakeClock(NOW))
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _on_execute)

    assert len(executed_sql) == 1
    assert pf0.cash == "10000.00000000"
    assert pf0.positions == []

    # 2) İki sembolde alım + kısmi satış yap
    for sym, side, qty in (
        ("BTCUSDT", "BUY", "0.02"),
        ("ETHUSDT", "BUY", "1.0"),
        ("BTCUSDT", "SELL", "0.01"),
    ):
        async with SessionLocal() as session:
            await execute_order(
                session, user_id, OrderRequest(uuid.uuid4(), sym, side, Decimal(qty)), quotes
            )

    executed_sql.clear()
    event.listen(engine.sync_engine, "before_cursor_execute", _on_execute)
    try:
        async with SessionLocal() as session:
            pf1 = await build_portfolio(session, user_id, QuoteStore(), quotes, FakeClock(NOW))
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _on_execute)

    assert len(executed_sql) == 1
    assert [p.symbol for p in pf1.positions] == ["BTCUSDT", "ETHUSDT"]


@pytest.mark.asyncio
async def test_build_portfolio_never_observes_torn_read_during_concurrent_orders(user_id, quotes):
    """Eşzamanlı alım/satım emirleri commit olurken yapılan her portföy okumasında
    nakit + Σ(miktar × ortalama maliyet) − gerçekleşmiş K/Z == başlangıç bakiyesi (10000)
    muhasebe değişmezi korunmalıdır."""
    stop = asyncio.Event()
    reads = 0

    async def writer():
        for i in range(6):
            side = "BUY" if i % 2 == 0 else "SELL"
            async with SessionLocal() as session:
                await execute_order(
                    session,
                    user_id,
                    OrderRequest(uuid.uuid4(), "BTCUSDT", side, Decimal("0.01")),
                    quotes,
                )
        stop.set()

    async def reader():
        nonlocal reads
        while not stop.is_set() or reads < 5:
            async with SessionLocal() as session:
                pf = await build_portfolio(session, user_id, QuoteStore(), quotes, FakeClock(NOW))
            reads += 1
            cash = Decimal(pf.cash)
            realized = Decimal(pf.realized_pnl)
            total_cost = sum(
                (mul(Decimal(p.quantity), Decimal(p.avg_cost)) for p in pf.positions),
                Decimal("0"),
            )
            # Yırtık okuma (ör. alış öncesi nakit + alış sonrası pozisyon) bu eşitliği bozar
            assert q8(cash + total_cost - realized) == Decimal("10000.00000000")
            await asyncio.sleep(0)

    await asyncio.gather(writer(), reader())
    assert reads >= 5
