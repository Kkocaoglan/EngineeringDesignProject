"""trades.source: işlem anındaki MARKET_SOURCE kaydı, API çıktısı ve DB kısıtı."""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import engine
from app.main import app
from app.models import Account, Order, Trade, User
from app.orders.router import UserDep
from app.orders.service import OrderRequest, execute_order


async def _buy_btc(user_id: uuid.UUID, quotes) -> dict:
    req = OrderRequest(uuid.uuid4(), "BTCUSDT", "BUY", Decimal("0.01"))
    async with AsyncSession(engine, expire_on_commit=False) as session:
        return await execute_order(session, user_id, req, quotes)


async def test_trade_source_uses_default_setting(user_id, quotes):
    expected = get_settings().market_source
    resp = await _buy_btc(user_id, quotes)
    assert "source" not in resp

    async with AsyncSession(engine) as session:
        source = (await session.execute(
            select(Trade.source).where(Trade.id == uuid.UUID(resp["trade_id"]))
        )).scalar_one()
    assert source == expected


async def test_trade_source_reflects_monkeypatched_setting(user_id, quotes, monkeypatch):
    monkeypatch.setattr(get_settings(), "market_source", "random")
    resp = await _buy_btc(user_id, quotes)

    async with AsyncSession(engine) as session:
        source = (await session.execute(
            select(Trade.source).where(Trade.id == uuid.UUID(resp["trade_id"]))
        )).scalar_one()
    assert source == "random"


async def test_trades_endpoints_return_source(client, user_id, quotes, monkeypatch):
    monkeypatch.setattr(get_settings(), "market_source", "random")
    resp = await _buy_btc(user_id, quotes)
    trade_id = resp["trade_id"]

    user_dep = UserDep.__metadata__[0].dependency
    monkeypatch.setitem(
        app.dependency_overrides,
        user_dep,
        lambda: User(id=user_id, email=f"{user_id}@test.com"),
    )

    list_resp = await client.get("/trades")
    assert list_resp.status_code == 200
    items = list_resp.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == trade_id
    assert items[0]["source"] == "random"

    detail_resp = await client.get(f"/trades/{trade_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["id"] == trade_id
    assert detail["source"] == "random"


async def test_invalid_trade_source_rejected_by_db_constraint(user_id):
    async with AsyncSession(engine, expire_on_commit=False) as session:
        account_id = (await session.execute(
            select(Account.id).where(Account.user_id == user_id)
        )).scalar_one()
        order = Order(
            account_id=account_id,
            idempotency_key=uuid.uuid4(),
            request_hash="a" * 64,
            symbol="BTCUSDT",
            side="BUY",
            requested_quantity=Decimal("0.01"),
            status="FILLED",
            response={},
        )
        session.add(order)
        await session.commit()
        order_id = order.id

    with pytest.raises(IntegrityError) as exc_info:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO trades "
                    "(id, order_id, account_id, symbol, side, quantity, price, notional, "
                    "fee, fee_rate, bid, ask, quote_received_at, source) VALUES "
                    "(:id, :oid, :aid, 'BTCUSDT', 'BUY', 0.01, 100000, 1000, "
                    "1, 0.001, 100000, 100010, now(), 'invalid')"
                ),
                {"id": uuid.uuid4(), "oid": order_id, "aid": account_id},
            )
    assert "ck_trades_source" in str(exc_info.value)
