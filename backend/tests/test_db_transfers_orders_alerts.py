"""Migration 0005 kısıt testleri: cash_entries transferleri, limit/stop emirler, price_alerts."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import engine


async def _insert_user_and_account(conn, cash: str = "10000") -> uuid.UUID:
    user_id, account_id = uuid.uuid4(), uuid.uuid4()
    await conn.execute(
        text("INSERT INTO users (id, email, password_hash) VALUES (:id, :e, 'x')"),
        {"id": user_id, "e": f"{user_id}@test.com"},
    )
    await conn.execute(
        text("INSERT INTO accounts (id, user_id, cash) VALUES (:id, :u, :c)"),
        {"id": account_id, "u": user_id, "c": cash},
    )
    return account_id


async def _insert_order(
    conn,
    account_id: uuid.UUID,
    *,
    side: str = "BUY",
    order_type: str = "MARKET",
    limit_price: str | None = None,
    stop_price: str | None = None,
    status: str = "FILLED",
    reject_reason: str | None = None,
) -> uuid.UUID:
    order_id = uuid.uuid4()
    await conn.execute(
        text(
            "INSERT INTO orders "
            "(id, account_id, idempotency_key, request_hash, symbol, side, order_type, "
            "requested_quantity, limit_price, stop_price, status, reject_reason, response) "
            "VALUES (:id, :a, :k, 'hash', 'BTCUSDT', :side, :ot, 0.1, :lp, :sp, :st, :rr, '{}')"
        ),
        {
            "id": order_id,
            "a": account_id,
            "k": uuid.uuid4(),
            "side": side,
            "ot": order_type,
            "lp": limit_price,
            "sp": stop_price,
            "st": status,
            "rr": reject_reason,
        },
    )
    return order_id


async def _insert_trade(conn, account_id: uuid.UUID, order_id: uuid.UUID) -> uuid.UUID:
    trade_id = uuid.uuid4()
    await conn.execute(
        text(
            "INSERT INTO trades "
            "(id, order_id, account_id, symbol, side, quantity, price, notional, fee, fee_rate, "
            "bid, ask, quote_received_at) "
            "VALUES (:id, :o, :a, 'BTCUSDT', 'BUY', 0.1, 100000, 10000, 10, 0.001, "
            "99990, 100000, NOW())"
        ),
        {"id": trade_id, "o": order_id, "a": account_id},
    )
    return trade_id


async def _insert_alert(
    conn,
    account_id: uuid.UUID,
    *,
    direction: str = "ABOVE",
    price: str = "100000",
    status: str = "ACTIVE",
) -> uuid.UUID:
    alert_id = uuid.uuid4()
    await conn.execute(
        text(
            "INSERT INTO price_alerts (id, account_id, symbol, direction, price, status) "
            "VALUES (:id, :a, 'BTCUSDT', :dir, :price, :st)"
        ),
        {"id": alert_id, "a": account_id, "dir": direction, "price": price, "st": status},
    )
    return alert_id


async def test_cash_entry_valid_transfers_and_null_keys():
    async with engine.begin() as conn:
        account_id = await _insert_user_and_account(conn)
        for _ in range(2):
            await conn.execute(
                text(
                    "INSERT INTO cash_entries (id, account_id, amount, kind) "
                    "VALUES (:id, :a, 1000, 'INITIAL')"
                ),
                {"id": uuid.uuid4(), "a": account_id},
            )
        await conn.execute(
            text(
                "INSERT INTO cash_entries "
                "(id, account_id, amount, kind, idempotency_key, request_hash) "
                "VALUES (:id, :a, 500, 'DEPOSIT', :k, 'h1')"
            ),
            {"id": uuid.uuid4(), "a": account_id, "k": uuid.uuid4()},
        )
        await conn.execute(
            text(
                "INSERT INTO cash_entries "
                "(id, account_id, amount, kind, idempotency_key, request_hash) "
                "VALUES (:id, :a, -200, 'WITHDRAW', :k, 'h2')"
            ),
            {"id": uuid.uuid4(), "a": account_id, "k": uuid.uuid4()},
        )


async def test_cash_entry_invalid_kind_rejected():
    with pytest.raises(IntegrityError, match="ck_cash_entries_kind"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            await conn.execute(
                text(
                    "INSERT INTO cash_entries (id, account_id, amount, kind) "
                    "VALUES (:id, :a, 10, 'BONUS')"
                ),
                {"id": uuid.uuid4(), "a": account_id},
            )


async def test_cash_entry_idempotency_key_unique_per_account():
    shared_key = uuid.uuid4()
    async with engine.begin() as conn:
        account_1 = await _insert_user_and_account(conn)
        account_2 = await _insert_user_and_account(conn)
        for acc in (account_1, account_2):
            await conn.execute(
                text(
                    "INSERT INTO cash_entries (id, account_id, amount, kind, idempotency_key) "
                    "VALUES (:id, :a, 100, 'DEPOSIT', :k)"
                ),
                {"id": uuid.uuid4(), "a": acc, "k": shared_key},
            )

    with pytest.raises(IntegrityError, match="uq_cash_entries_account_key"):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO cash_entries (id, account_id, amount, kind, idempotency_key) "
                    "VALUES (:id, :a, 100, 'DEPOSIT', :k)"
                ),
                {"id": uuid.uuid4(), "a": account_1, "k": shared_key},
            )


@pytest.mark.parametrize(("kind", "amount"), [("DEPOSIT", "100"), ("WITHDRAW", "-100")])
async def test_cash_entry_transfer_requires_idempotency_key(kind: str, amount: str):
    with pytest.raises(IntegrityError, match="ck_cash_entries_transfer"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            await conn.execute(
                text(
                    "INSERT INTO cash_entries (id, account_id, amount, kind) "
                    "VALUES (:id, :a, :amt, :kind)"
                ),
                {"id": uuid.uuid4(), "a": account_id, "amt": amount, "kind": kind},
            )


@pytest.mark.parametrize(
    ("kind", "amount"),
    [("DEPOSIT", "0"), ("DEPOSIT", "-10"), ("WITHDRAW", "0"), ("WITHDRAW", "10")],
)
async def test_cash_entry_transfer_sign_enforced(kind: str, amount: str):
    with pytest.raises(IntegrityError, match="ck_cash_entries_transfer"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            await conn.execute(
                text(
                    "INSERT INTO cash_entries (id, account_id, amount, kind, idempotency_key) "
                    "VALUES (:id, :a, :amt, :kind, :k)"
                ),
                {
                    "id": uuid.uuid4(),
                    "a": account_id,
                    "amt": amount,
                    "kind": kind,
                    "k": uuid.uuid4(),
                },
            )


@pytest.mark.parametrize(("kind", "amount"), [("DEPOSIT", "50"), ("WITHDRAW", "-50")])
async def test_cash_entry_transfer_forbids_trade_id(kind: str, amount: str):
    with pytest.raises(IntegrityError, match="ck_cash_entries_transfer"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            order_id = await _insert_order(conn, account_id)
            trade_id = await _insert_trade(conn, account_id, order_id)
            await conn.execute(
                text(
                    "INSERT INTO cash_entries "
                    "(id, account_id, amount, kind, trade_id, idempotency_key) "
                    "VALUES (:id, :a, :amt, :kind, :t, :k)"
                ),
                {
                    "id": uuid.uuid4(),
                    "a": account_id,
                    "amt": amount,
                    "kind": kind,
                    "t": trade_id,
                    "k": uuid.uuid4(),
                },
            )


async def test_order_defaults_keep_market_and_filled():
    order_id = uuid.uuid4()
    async with engine.begin() as conn:
        account_id = await _insert_user_and_account(conn)
        await conn.execute(
            text(
                "INSERT INTO orders "
                "(id, account_id, idempotency_key, request_hash, symbol, side, "
                "requested_quantity, status, response) "
                "VALUES (:id, :a, :k, 'hash', 'BTCUSDT', 'BUY', 0.1, 'FILLED', '{}')"
            ),
            {"id": order_id, "a": account_id, "k": uuid.uuid4()},
        )
        row = (
            await conn.execute(
                text("SELECT order_type, status, updated_at FROM orders WHERE id = :id"),
                {"id": order_id},
            )
        ).one()
    assert row.order_type == "MARKET"
    assert row.status == "FILLED"
    assert row.updated_at is not None


async def test_order_valid_limit_stop_and_statuses():
    async with engine.begin() as conn:
        account_id = await _insert_user_and_account(conn)
        await _insert_order(
            conn, account_id, side="BUY", order_type="LIMIT", limit_price="95000", status="OPEN"
        )
        await _insert_order(
            conn,
            account_id,
            side="SELL",
            order_type="LIMIT",
            limit_price="105000",
            status="CANCELLED",
        )
        await _insert_order(
            conn,
            account_id,
            side="SELL",
            order_type="STOP",
            stop_price="90000",
            status="REJECTED",
            reject_reason="INSUFFICIENT_POSITION",
        )


async def test_order_invalid_status_rejected():
    with pytest.raises(IntegrityError, match="ck_orders_status"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            await _insert_order(conn, account_id, status="PENDING")


async def test_order_invalid_type_rejected():
    with pytest.raises(IntegrityError, match="ck_orders_type"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            await _insert_order(conn, account_id, order_type="TRAILING")


@pytest.mark.parametrize("limit_price", [None, "0", "-10"])
async def test_order_limit_requires_positive_limit_price(limit_price: str | None):
    with pytest.raises(IntegrityError, match="ck_orders_limit_price"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            await _insert_order(
                conn, account_id, order_type="LIMIT", limit_price=limit_price, status="OPEN"
            )


@pytest.mark.parametrize(
    ("order_type", "side", "stop_price"),
    [("MARKET", "BUY", None), ("STOP", "SELL", "90000")],
)
async def test_order_non_limit_forbids_limit_price(
    order_type: str, side: str, stop_price: str | None
):
    with pytest.raises(IntegrityError, match="ck_orders_limit_price"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            await _insert_order(
                conn,
                account_id,
                side=side,
                order_type=order_type,
                limit_price="100000",
                stop_price=stop_price,
                status="OPEN",
            )


@pytest.mark.parametrize("stop_price", [None, "0", "-10"])
async def test_order_stop_requires_positive_stop_price(stop_price: str | None):
    with pytest.raises(IntegrityError, match="ck_orders_stop_price"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            await _insert_order(
                conn,
                account_id,
                side="SELL",
                order_type="STOP",
                stop_price=stop_price,
                status="OPEN",
            )


@pytest.mark.parametrize(
    ("order_type", "limit_price"),
    [("MARKET", None), ("LIMIT", "100000")],
)
async def test_order_non_stop_forbids_stop_price(order_type: str, limit_price: str | None):
    with pytest.raises(IntegrityError, match="ck_orders_stop_price"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            await _insert_order(
                conn,
                account_id,
                order_type=order_type,
                limit_price=limit_price,
                stop_price="90000",
                status="OPEN",
            )


async def test_order_stop_must_be_sell():
    with pytest.raises(IntegrityError, match="ck_orders_stop_sell"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            await _insert_order(
                conn, account_id, side="BUY", order_type="STOP", stop_price="90000", status="OPEN"
            )


async def test_price_alert_valid_and_default_status():
    alert_id = uuid.uuid4()
    async with engine.begin() as conn:
        account_id = await _insert_user_and_account(conn)
        await conn.execute(
            text(
                "INSERT INTO price_alerts (id, account_id, symbol, direction, price) "
                "VALUES (:id, :a, 'BTCUSDT', 'ABOVE', 105000)"
            ),
            {"id": alert_id, "a": account_id},
        )
        status = (
            await conn.execute(
                text("SELECT status FROM price_alerts WHERE id = :id"),
                {"id": alert_id},
            )
        ).scalar_one()
        await _insert_alert(conn, account_id, direction="BELOW", status="TRIGGERED")
        await _insert_alert(conn, account_id, direction="ABOVE", status="CANCELLED")
    assert status == "ACTIVE"


async def test_price_alert_invalid_direction_rejected():
    with pytest.raises(IntegrityError, match="ck_price_alerts_direction"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            await _insert_alert(conn, account_id, direction="EQUAL")


@pytest.mark.parametrize("price", ["0", "-1"])
async def test_price_alert_price_must_be_positive(price: str):
    with pytest.raises(IntegrityError, match="ck_price_alerts_price"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            await _insert_alert(conn, account_id, price=price)


async def test_price_alert_invalid_status_rejected():
    with pytest.raises(IntegrityError, match="ck_price_alerts_status"):
        async with engine.begin() as conn:
            account_id = await _insert_user_and_account(conn)
            await _insert_alert(conn, account_id, status="PAUSED")
