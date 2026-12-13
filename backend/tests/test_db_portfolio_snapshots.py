"""portfolio_snapshots tablosu: kısıtlar ve 8 ondalık hassasiyet (K1 · görev 67).
Kod hata yapsa bile veritabanı negatif değeri ya da sahipsiz kaydı kabul etmemeli."""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import engine


async def _account_id(user_id: uuid.UUID) -> uuid.UUID:
    async with engine.connect() as conn:
        return (await conn.execute(
            text("SELECT id FROM accounts WHERE user_id = :u"), {"u": user_id}
        )).scalar_one()


async def _insert_snapshot(conn, account_id, equity: str) -> uuid.UUID:
    snapshot_id = uuid.uuid4()
    await conn.execute(
        text("INSERT INTO portfolio_snapshots (id, account_id, equity) "
             "VALUES (:id, :a, :e)"),
        {"id": snapshot_id, "a": account_id, "e": equity},
    )
    return snapshot_id


async def test_snapshot_insert_sets_taken_at_default(user_id):
    account_id = await _account_id(user_id)
    async with engine.begin() as conn:
        snapshot_id = await _insert_snapshot(conn, account_id, "10000")
    async with engine.connect() as conn:
        taken_at = (await conn.execute(
            text("SELECT taken_at FROM portfolio_snapshots WHERE id = :id"), {"id": snapshot_id}
        )).scalar_one()
    assert taken_at is not None


async def test_negative_equity_is_rejected(user_id):
    account_id = await _account_id(user_id)
    with pytest.raises(IntegrityError, match="ck_portfolio_snapshots_equity_nonneg"):
        async with engine.begin() as conn:
            await _insert_snapshot(conn, account_id, "-0.00000001")


async def test_snapshot_requires_existing_account(user_id):
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await _insert_snapshot(conn, uuid.uuid4(), "100")


async def test_equity_keeps_eight_decimals(user_id):
    account_id = await _account_id(user_id)
    async with engine.begin() as conn:
        snapshot_id = await _insert_snapshot(conn, account_id, "12345.12345678")
    async with engine.connect() as conn:
        equity = (await conn.execute(
            text("SELECT equity FROM portfolio_snapshots WHERE id = :id"), {"id": snapshot_id}
        )).scalar_one()
    assert equity == Decimal("12345.12345678")
