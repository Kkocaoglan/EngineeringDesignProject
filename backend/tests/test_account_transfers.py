"""Sahte para yatırma/çekme ve available_cash testleri (K1 · #124)."""

import asyncio
import uuid
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text

from app.account.service import available_cash, deposit, reserved_cash, withdraw
from app.db import SessionLocal, engine
from app.errors import AppError
from app.models import Account, Order
from app.reconcile import reconcile
from tests.conftest import cash_of

PASSWORD = "guclu-sifre-123"
EVIL = {"Origin": "https://kotu-site.com"}


async def _login(client, email="ayse@example.com") -> uuid.UUID:
    await client.post("/auth/register", json={"email": email, "password": PASSWORD})
    r = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200
    return uuid.UUID(r.json()["id"])


async def _post_transfer(client, kind: str, amount, key=None, extra_headers=None):
    path = "/account/deposit" if kind == "DEPOSIT" else "/account/withdraw"
    headers = {} if key == "" else {"Idempotency-Key": str(key or uuid.uuid4())}
    if extra_headers:
        headers |= extra_headers
    return await client.post(path, json={"amount": amount}, headers=headers)


async def _cash_entry_count() -> int:
    async with engine.connect() as conn:
        return (await conn.execute(text("SELECT count(*) FROM cash_entries"))).scalar_one()


async def _reconcile_issues():
    async with engine.connect() as conn:
        return await reconcile(conn)


async def test_deposit_increases_balance_and_reconciles(client):
    await _login(client)
    r = await _post_transfer(client, "DEPOSIT", "500.00000000")
    assert r.status_code == 201
    body = r.json()
    assert body["kind"] == "DEPOSIT"
    assert body["amount"] == "500.00000000"
    assert body["cash_after"] == "10500.00000000"
    assert body["created_at"].endswith("Z")

    me = (await client.get("/me")).json()
    assert me["cash"] == "10500.00000000"
    assert me["available_cash"] == "10500.00000000"
    assert await _reconcile_issues() == []


async def test_withdraw_decreases_balance_and_reconciles(client):
    await _login(client)
    r = await _post_transfer(client, "WITHDRAW", "200.00000000")
    assert r.status_code == 201
    body = r.json()
    assert body["kind"] == "WITHDRAW"
    assert body["amount"] == "200.00000000"
    assert body["cash_after"] == "9800.00000000"
    assert body["created_at"].endswith("Z")

    me = (await client.get("/me")).json()
    assert me["cash"] == "9800.00000000"
    assert me["available_cash"] == "9800.00000000"
    assert await _reconcile_issues() == []


async def test_withdraw_more_than_cash_returns_422_and_writes_nothing(client):
    await _login(client)
    before = await _cash_entry_count()
    r = await _post_transfer(client, "WITHDRAW", "10000.00000001")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INSUFFICIENT_FUNDS"
    assert await _cash_entry_count() == before
    assert (await client.get("/me")).json()["cash"] == "10000.00000000"


async def test_idempotency_same_key_same_amount_returns_first_response(client):
    await _login(client)
    key = uuid.uuid4()
    first = await _post_transfer(client, "DEPOSIT", "500", key=key)
    second = await _post_transfer(client, "DEPOSIT", "500.00000000", key=key)
    assert (first.status_code, second.status_code) == (201, 201)
    assert first.json() == second.json()
    assert await _cash_entry_count() == 2  # INITIAL + tek DEPOSIT
    assert (await client.get("/me")).json()["cash"] == "10500.00000000"

    # Sonradan başka işlem yapılsa bile eski anahtarın tekrarında ilk cevap korunur.
    third = await _post_transfer(client, "DEPOSIT", "100")
    assert third.status_code == 201
    replay = await _post_transfer(client, "DEPOSIT", "500.00000000", key=key)
    assert replay.status_code == 201
    assert replay.json() == first.json()


async def test_idempotency_same_key_different_amount_or_kind_returns_422(client):
    await _login(client)
    key = uuid.uuid4()
    assert (await _post_transfer(client, "DEPOSIT", "500", key=key)).status_code == 201
    before = await _cash_entry_count()

    diff_amount = await _post_transfer(client, "DEPOSIT", "600", key=key)
    assert diff_amount.status_code == 422
    assert diff_amount.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"

    diff_kind = await _post_transfer(client, "WITHDRAW", "500", key=key)
    assert diff_kind.status_code == 422
    assert diff_kind.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert await _cash_entry_count() == before


@pytest.mark.parametrize(
    "bad_amount",
    ["0", "0.00000000", "-10", "1000000.00000001", "1000001", "1.123456789", "1234567890123", 500],
)
async def test_invalid_amounts_return_422_validation_error(client, bad_amount):
    await _login(client)
    before = await _cash_entry_count()
    r = await _post_transfer(client, "DEPOSIT", bad_amount)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert await _cash_entry_count() == before


async def test_missing_or_invalid_idempotency_key_returns_400(client):
    await _login(client)
    missing = await _post_transfer(client, "DEPOSIT", "100", key="")
    assert missing.status_code == 400
    assert missing.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"

    invalid = await _post_transfer(client, "DEPOSIT", "100", key="gecersiz-uuid")
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "IDEMPOTENCY_KEY_INVALID"


async def test_transfers_require_login(client):
    assert (await _post_transfer(client, "DEPOSIT", "100")).status_code == 401
    assert (await _post_transfer(client, "WITHDRAW", "100")).status_code == 401
    assert (await client.get("/account/transfers")).status_code == 401


@pytest.mark.parametrize("kind", ["DEPOSIT", "WITHDRAW"])
async def test_foreign_origin_is_rejected_with_403(client, kind):
    await _login(client)
    before = await _cash_entry_count()
    r = await _post_transfer(client, kind, "100", extra_headers=EVIL)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "BAD_ORIGIN"
    assert await _cash_entry_count() == before


async def test_available_cash_respects_open_limit_buy_orders(client):
    uid = await _login(client)
    async with SessionLocal() as session:
        async with session.begin():
            account = (
                await session.execute(select(Account).where(Account.user_id == uid))
            ).scalar_one()
            # Açık LIMIT BUY: 0.1 × 50000 × 1.001 = 5005.00000000 ayrılır.
            session.add(
                Order(
                    account_id=account.id,
                    idempotency_key=uuid.uuid4(),
                    request_hash="a" * 64,
                    symbol="BTCUSDT",
                    side="BUY",
                    order_type="LIMIT",
                    requested_quantity=D("0.1"),
                    limit_price=D("50000"),
                    status="OPEN",
                    response={},
                )
            )
            # Açık LIMIT SELL ve iptal edilmiş LIMIT BUY nakit ayırmamalı.
            session.add(
                Order(
                    account_id=account.id,
                    idempotency_key=uuid.uuid4(),
                    request_hash="b" * 64,
                    symbol="BTCUSDT",
                    side="SELL",
                    order_type="LIMIT",
                    requested_quantity=D("0.1"),
                    limit_price=D("60000"),
                    status="OPEN",
                    response={},
                )
            )
            session.add(
                Order(
                    account_id=account.id,
                    idempotency_key=uuid.uuid4(),
                    request_hash="c" * 64,
                    symbol="BTCUSDT",
                    side="BUY",
                    order_type="LIMIT",
                    requested_quantity=D("0.1"),
                    limit_price=D("50000"),
                    status="CANCELLED",
                    response={},
                )
            )

    async with SessionLocal() as session:
        account = (
            await session.execute(select(Account).where(Account.user_id == uid))
        ).scalar_one()
        assert await reserved_cash(session, account.id, D("0.001")) == D("5005.00000000")
        assert await available_cash(session, account, D("0.001")) == D("4995.00000000")

    me = (await client.get("/me")).json()
    assert me["cash"] == "10000.00000000"
    assert me["available_cash"] == "4995.00000000"

    blocked = await _post_transfer(client, "WITHDRAW", "4995.00000001")
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "INSUFFICIENT_FUNDS"

    ok = await _post_transfer(client, "WITHDRAW", "4995.00000000")
    assert ok.status_code == 201
    assert ok.json()["cash_after"] == "5005.00000000"


async def test_list_transfers_filters_orders_and_limits_to_50(client):
    uid = await _login(client, "ayse@example.com")
    for idx in range(1, 56):
        async with SessionLocal() as session:
            if idx % 2 == 0:
                await withdraw(session, uid, D(str(idx)), uuid.uuid4())
            else:
                await deposit(session, uid, D(str(idx)), uuid.uuid4())

    r = await client.get("/account/transfers")
    assert r.status_code == 200
    items = r.json()
    assert len(items) == 50
    assert all(item["kind"] in ("DEPOSIT", "WITHDRAW") for item in items)
    timestamps = [item["created_at"] for item in items]
    assert timestamps == sorted(timestamps, reverse=True)
    assert items[0]["amount"] == "55.00000000"
    assert items[0]["kind"] == "DEPOSIT"

    # Başka kullanıcı bu transferleri göremez.
    await client.post("/auth/logout")
    await _login(client, "mehmet@example.com")
    assert (await client.get("/account/transfers")).json() == []


async def test_rate_limit_applies_per_account(client):
    await _login(client)
    for _ in range(5):
        r = await _post_transfer(client, "DEPOSIT", "10")
        assert r.status_code == 201
    limited = await _post_transfer(client, "DEPOSIT", "10")
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "TOO_MANY_REQUESTS"
    assert "retry-after" in limited.headers


async def _one_withdraw(user_id: uuid.UUID, amount: D) -> str:
    try:
        async with SessionLocal() as session:
            await withdraw(session, user_id, amount, uuid.uuid4())
        return "OK"
    except AppError as exc:
        return exc.code


@pytest.mark.parametrize("run", range(5))
async def test_10_parallel_withdrawals_never_overdraw(user_id, run):
    """10.000 USDT bakiyeli hesaba paralel 10 adet 3.000 USDT çekme: tam 3'ü geçer."""
    results = await asyncio.gather(*(_one_withdraw(user_id, D("3000")) for _ in range(10)))

    assert results.count("OK") == 3, results
    assert results.count("INSUFFICIENT_FUNDS") == 7, results
    assert D(await cash_of(user_id)) == D("1000.00000000")
    assert await _cash_entry_count() == 4  # 1 INITIAL + 3 WITHDRAW
    assert await _reconcile_issues() == []
