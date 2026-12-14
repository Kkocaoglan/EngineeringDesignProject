"""Mutabakat maliyet ve nakit-işlem eşleşmesi testleri (Issue #82)."""

import uuid
from decimal import Decimal as D

from sqlalchemy import text

from app.db import SessionLocal, engine
from app.orders.service import OrderRequest, execute_order
from app.reconcile import reconcile


async def run(user_id, quotes, side, qty, symbol="BTCUSDT"):
    req = OrderRequest(uuid.uuid4(), symbol, side, D(qty))
    async with SessionLocal() as session:
        return await execute_order(session, user_id, req, quotes)


async def issues():
    async with engine.connect() as conn:
        return await reconcile(conn)


async def test_multi_trades_and_full_exit_leave_zero_inconsistencies(user_id, quotes):
    """Farklı fiyatlarda alım, kısmi satış ve tam kapanıştan sonra 0 tutarsızlık."""
    await run(user_id, quotes, "BUY", "0.02")
    quotes.set("BTCUSDT", bid="103000", ask="103010")
    await run(user_id, quotes, "BUY", "0.01")
    quotes.set("BTCUSDT", bid="105000", ask="105010")
    await run(user_id, quotes, "SELL", "0.015")

    await run(user_id, quotes, "BUY", "0.5", symbol="ETHUSDT")
    quotes.set("ETHUSDT", bid="3100", ask="3101")
    await run(user_id, quotes, "SELL", "0.5", symbol="ETHUSDT")

    assert await issues() == []


async def test_detects_corrupted_cost_basis(user_id, quotes):
    await run(user_id, quotes, "BUY", "0.02")
    await run(user_id, quotes, "SELL", "0.01")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE positions SET cost_basis = cost_basis + 12.5 WHERE symbol = 'BTCUSDT'")
        )

    found = await issues()
    assert len(found) == 1
    assert (found[0].kind, found[0].symbol) == ("cost", "BTCUSDT")
    assert found[0].actual - found[0].expected == D("12.5")
    assert "maliyet BTCUSDT" in str(found[0])


async def test_detects_nonzero_cost_when_quantity_is_zero(user_id, quotes):
    await run(user_id, quotes, "BUY", "0.02")
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE positions SET quantity = 0 WHERE symbol = 'BTCUSDT'"))

    found = await issues()
    cost_zero = [i for i in found if i.kind == "cost_zero"]
    assert len(cost_zero) == 1
    assert (cost_zero[0].symbol, cost_zero[0].expected) == ("BTCUSDT", D("0"))
    assert cost_zero[0].actual > D("0")
    assert "miktar 0" in str(cost_zero[0])


async def test_detects_duplicate_cash_entry_for_trade(user_id, quotes):
    """Aynı işleme ikinci bir cash_entries satırı eklenince (tutar 0 olsa bile) yakalanır."""
    await run(user_id, quotes, "BUY", "0.02")
    async with engine.begin() as conn:
        trade_id, account_id = (
            await conn.execute(text("SELECT id, account_id FROM trades LIMIT 1"))
        ).one()
        await conn.execute(
            text(
                "INSERT INTO cash_entries (id, account_id, amount, kind, trade_id) "
                "VALUES (:id, :a, 0, 'BUY', :t)"
            ),
            {"id": uuid.uuid4(), "a": account_id, "t": trade_id},
        )

    found = await issues()
    assert len(found) == 1
    assert (found[0].kind, found[0].symbol) == ("cash_entry", "BTCUSDT")
    assert "2 kayıt" in str(found[0])


async def test_detects_initial_cash_entry_with_trade_id(user_id, quotes):
    """trade_id dolu INITIAL nakit kaydı yakalanır."""
    await run(user_id, quotes, "BUY", "0.01")
    async with engine.begin() as conn:
        trade_id, account_id = (
            await conn.execute(text("SELECT id, account_id FROM trades LIMIT 1"))
        ).one()
        await conn.execute(
            text(
                "INSERT INTO cash_entries (id, account_id, amount, kind, trade_id) "
                "VALUES (:id, :a, 10, 'INITIAL', :t)"
            ),
            {"id": uuid.uuid4(), "a": account_id, "t": trade_id},
        )
        await conn.execute(
            text("UPDATE accounts SET cash = cash + 10 WHERE id = :a"),
            {"a": account_id},
        )

    found = await issues()
    assert len(found) == 1
    assert (found[0].kind, found[0].symbol) == ("cash_entry", "BTCUSDT")
    assert "tür/hesap uyumsuz" in str(found[0])


async def test_detects_orphan_trade_cash_entry_without_trade_id(user_id):
    """trade_id NULL olan BUY/SELL nakit kaydı yakalanır."""
    async with engine.begin() as conn:
        account_id = (
            await conn.execute(
                text("SELECT id FROM accounts WHERE user_id = :u"), {"u": user_id}
            )
        ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO cash_entries (id, account_id, amount, kind) "
                "VALUES (:id, :a, -10, 'BUY')"
            ),
            {"id": uuid.uuid4(), "a": account_id},
        )
        await conn.execute(
            text("UPDATE accounts SET cash = cash - 10 WHERE id = :a"),
            {"a": account_id},
        )

    found = await issues()
    assert len(found) == 1
    assert (found[0].kind, found[0].symbol, found[0].expected, found[0].actual) == (
        "cash_entry",
        None,
        D("0"),
        D("-10"),
    )
