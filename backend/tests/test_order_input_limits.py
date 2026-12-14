"""POST /orders sayı alanı hane sınırı testleri (Issue #78)."""

import uuid

import pytest
from pydantic import ValidationError

from app.main import app
from app.orders.quotes import get_quote_source
from app.orders.schemas import OrderIn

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


def assert_validation_422(response) -> None:
    """422 cevabının iş kuralı değil şema doğrulama hatası olduğunu doğrular.
    Hem FastAPI varsayılanını ({"detail": [...]}) hem de tek tip hata zarfını
    ({"error": {"code": "VALIDATION_ERROR", ...}}) kabul eder."""
    assert response.status_code == 422
    body = response.json()
    if "detail" in body:
        assert isinstance(body["detail"], list) and body["detail"]
        assert "error" not in body
    else:
        error = body.get("error")
        assert isinstance(error, dict) and error.get("code") == "VALIDATION_ERROR", body


# --- Şema seviyesi doğrudan model testleri ---------------------------------------------------


@pytest.mark.parametrize("field", ["quantity", "expected_price"])
@pytest.mark.parametrize(
    "value",
    [
        "0.010000001",  # 9 ondalık
        "1234567890123",  # 13 tam hane
        "١٢.٥",  # Arapça rakamlar
        "１２３",  # tam genişlik rakamlar
    ],
)
def test_order_in_rejects_invalid_decimal_str(field, value):
    payload = {"symbol": "BTCUSDT", "side": "BUY", "quantity": "0.01"} | {field: value}
    with pytest.raises(ValidationError) as exc_info:
        OrderIn(**payload)
    assert any(err["loc"] and err["loc"][0] == field for err in exc_info.value.errors())


@pytest.mark.parametrize("field", ["quantity", "expected_price"])
@pytest.mark.parametrize(
    "value",
    [
        "999999999999.99999999",  # 12 tam + 8 ondalık üst sınır
        "999999999999",  # 12 tam hane
        "0.00000001",  # 8 ondalık hane
    ],
)
def test_order_in_accepts_boundary_decimal_str(field, value):
    payload = {"symbol": "BTCUSDT", "side": "BUY", "quantity": "0.01"} | {field: value}
    parsed = OrderIn(**payload)
    assert getattr(parsed, field) == value


# --- HTTP seviyesi testler -------------------------------------------------------------------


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
    assert_validation_422(r)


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
    assert_validation_422(r)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("quantity", "١٢.٥"),
        ("expected_price", "١٢.٥"),
        ("quantity", "１２３"),
        ("expected_price", "１２３"),
    ],
)
async def test_non_ascii_digits_are_rejected_with_422(client, assets, market, field, value):
    await login(client)
    r = await order(client, **{field: value})
    assert_validation_422(r)


async def test_max_expected_price_does_not_return_500(client, assets, market):
    """Sınırdaki en büyük expected_price (12 tam + 8 ondalık) taşma üretmeden 201 döner."""
    await login(client)
    r = await order(client, expected_price="999999999999.99999999")
    assert r.status_code == 201


async def test_eight_decimals_order_succeeds_with_201(client, assets, market):
    await login(client)
    r = await order(client, quantity="0.01000001", expected_price="100010.12345678")
    assert r.status_code == 201
