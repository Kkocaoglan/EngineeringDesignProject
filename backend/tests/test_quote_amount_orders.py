import uuid
from decimal import Decimal

import pytest

from app.config import get_settings
from app.main import app
from app.money import quantity_for_quote
from app.orders.quotes import get_quote_source
from tests.conftest import cash_of

PASSWORD = "guclu-sifre-123"


@pytest.fixture
def market(quotes):
    app.dependency_overrides[get_quote_source] = lambda: quotes
    yield quotes
    app.dependency_overrides.pop(get_quote_source, None)


async def login(client, email="ayse@example.com") -> uuid.UUID:
    r1 = await client.post("/auth/register", json={"email": email, "password": PASSWORD})
    assert r1.status_code == 201
    r2 = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r2.status_code == 200
    return uuid.UUID(r2.json()["id"])


async def post_order(client, key=None, **body):
    payload = {"symbol": "BTCUSDT", "side": "BUY"} | body
    headers = {"Idempotency-Key": str(key or uuid.uuid4())}
    return await client.post("/orders", json=payload, headers=headers)


async def test_market_buy_with_quote_amount(client, assets, market):
    uid = await login(client)
    r = await post_order(client, quote_amount="100")
    assert r.status_code == 201
    body = r.json()

    qty = Decimal(body["quantity"])
    price = Decimal(body["fill_price"])
    fee = Decimal(body["fee"])
    step = Decimal("0.00001")
    fee_rate = get_settings().fee_rate

    assert qty > 0
    assert qty % step == 0
    total = price * qty + fee
    assert total <= Decimal("100")
    max_gap = step * price * (Decimal("1") + fee_rate)
    assert Decimal("100") - total <= max_gap
    assert Decimal(body["cash_after"]) == Decimal("10000") - total
    assert Decimal(await cash_of(uid)) == Decimal("10000") - total


async def test_quote_amount_below_min_notional_rejected(client, assets, market):
    uid = await login(client)
    r = await post_order(client, quote_amount="3")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "FILTER_VIOLATION"
    assert Decimal(await cash_of(uid)) == Decimal("10000")


async def test_quote_amount_exceeds_balance_rejected(client, assets, market):
    uid = await login(client)
    r = await post_order(client, quote_amount="20000")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INSUFFICIENT_FUNDS"
    assert Decimal(await cash_of(uid)) == Decimal("10000")


async def test_quantity_and_quote_amount_mutually_exclusive(client, assets, market):
    await login(client)
    r1 = await post_order(client, quantity="0.001", quote_amount="100")
    assert r1.status_code == 422
    assert r1.json()["error"]["code"] == "VALIDATION_ERROR"

    r2 = await post_order(client)
    assert r2.status_code == 422
    assert r2.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_quote_amount_rejected_for_sell_and_limit(client, assets, market):
    await login(client)
    buy = await post_order(client, side="BUY", quantity="0.01")
    assert buy.status_code == 201

    r_sell = await post_order(client, side="SELL", quote_amount="100")
    assert r_sell.status_code == 422
    assert r_sell.json()["error"]["code"] == "VALIDATION_ERROR"

    r_limit = await post_order(
        client,
        side="BUY",
        type="LIMIT",
        limit_price="95000",
        quote_amount="100",
    )
    assert r_limit.status_code == 422
    assert r_limit.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_quote_amount_idempotency(client, assets, market):
    uid = await login(client)
    key = uuid.uuid4()

    r1 = await post_order(client, key=key, quote_amount="100")
    assert r1.status_code == 201
    cash_after_first = Decimal(await cash_of(uid))
    assert cash_after_first < Decimal("10000")

    r2 = await post_order(client, key=key, quote_amount="100")
    assert r2.status_code == 201
    assert r2.json()["order_id"] == r1.json()["order_id"]
    assert Decimal(await cash_of(uid)) == cash_after_first

    r3 = await post_order(client, key=key, quote_amount="200")
    assert r3.status_code == 422
    assert r3.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


async def test_quote_amount_json_number_rejected(client, assets, market):
    await login(client)
    r = await post_order(client, quote_amount=100)
    assert r.status_code == 422


def test_quantity_for_quote_unit():
    D = Decimal
    price = D("100010")
    fee_rate = D("0.001")
    step = D("0.00001")

    q = quantity_for_quote(D("100"), price, fee_rate, step)
    assert q > 0
    assert q % step == 0
    assert q * price * (D("1") + fee_rate) <= D("100")
    assert (q + step) * price * (D("1") + fee_rate) > D("100")

    assert quantity_for_quote(D("0.5"), price, fee_rate, step) == D("0")
