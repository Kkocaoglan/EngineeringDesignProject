"""POST /orders sayı alanı hane sınırı testleri (Issue #78)."""

import uuid

import pytest

from app.main import app
from app.orders.quotes import get_quote_source

PASSWORD = "guclu-sifre-123"


@pytest.fixture
def market(quotes):
    """Emir motoruna sahte fiyat kaynağını bağlar."""
    app.dependency_overrides[get_quote_source] = lambda: quotes
    yield quotes
    app.dependency_overrides.pop(get_quote_source, None)


async def login(client, email="ayse@example.com"):
    await client.post("/auth/register", json={"email": email, "password": PASSWORD})
    r = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200


async def order(client, **body):
    payload = {"symbol": "BTCUSDT", "side": "BUY", "quantity": "0.01"} | body
    return await client.post(
        "/orders",
        json=payload,
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("quantity", "0.010000001"),
        ("expected_price", "100010.123456789"),
    ],
)
async def test_nine_decimals_is_rejected_with_422(client, assets, market, field, value):
    await login(client)
    r = await order(client, **{field: value})
    assert r.status_code == 422


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("quantity", "1234567890123"),
        ("expected_price", "9999999999999"),
    ],
)
async def test_thirteen_integer_digits_is_rejected_with_422(client, assets, market, field, value):
    await login(client)
    r = await order(client, **{field: value})
    assert r.status_code == 422


async def test_max_expected_price_does_not_return_500(client, assets, market):
    """Sınırdaki en büyük expected_price (12 tam + 8 ondalık) NUMERIC taşması üretmez."""
    await login(client)
    r = await order(client, expected_price="999999999999.99999999")
    assert r.status_code == 201 or 400 <= r.status_code < 500


async def test_eight_decimals_order_succeeds_with_201(client, assets, market):
    await login(client)
    r = await order(client, quantity="0.01000001", expected_price="100010.12345678")
    assert r.status_code == 201
