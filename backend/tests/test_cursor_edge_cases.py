"""GET /trades sayfa imleci uç durum testleri (Issue #80)."""

import base64
import uuid

import pytest

from app.main import app
from app.orders.quotes import get_quote_source

PASSWORD = "guclu-sifre-123"


@pytest.fixture
def market(quotes):
    """Emir motoruna sahte fiyat kaynağını bağlar (K3'ün QuoteGuard'ı yerine)."""
    app.dependency_overrides[get_quote_source] = lambda: quotes
    yield quotes
    app.dependency_overrides.pop(get_quote_source, None)


async def login(client, email="ayse@example.com"):
    await client.post("/auth/register", json={"email": email, "password": PASSWORD})
    r = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200


async def order(client, **body):
    body = {"symbol": "BTCUSDT", "side": "BUY", "quantity": "0.01"} | body
    return await client.post("/orders", json=body, headers={"Idempotency-Key": str(uuid.uuid4())})


def _b64(raw: str) -> str:
    return base64.urlsafe_b64encode(raw.encode()).decode()


async def test_overflow_date_cursor_is_400(client, assets, market):
    await login(client)
    for bad_date in ("0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00"):
        cursor = _b64(f"{bad_date}|{uuid.uuid4()}")
        r = await client.get("/trades", params={"cursor": cursor})
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "BAD_CURSOR"


async def test_naive_datetime_cursor_is_400(client, assets, market):
    await login(client)
    cursor = _b64(f"2026-01-01T00:00:00|{uuid.uuid4()}")
    r = await client.get("/trades", params={"cursor": cursor})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "BAD_CURSOR"


async def test_three_part_cursor_is_400(client, assets, market):
    await login(client)
    cursor = _b64(f"2026-01-01T00:00:00+00:00|{uuid.uuid4()}|fazla")
    r = await client.get("/trades", params={"cursor": cursor})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "BAD_CURSOR"


async def test_non_utf8_cursor_is_400(client, assets, market):
    await login(client)
    cursor = base64.urlsafe_b64encode(b"\xff\xfe\xfd").decode()
    r = await client.get("/trades", params={"cursor": cursor})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "BAD_CURSOR"


async def test_trailing_junk_cursor_is_400(client, assets, market):
    await login(client)
    cursor = _b64(f"2026-01-01T00:00:00+00:00|{uuid.uuid4()}") + "!!!"
    r = await client.get("/trades", params={"cursor": cursor})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "BAD_CURSOR"


async def test_offset_datetime_cursor_is_200(client, assets, market):
    await login(client)
    cursor = _b64(f"2026-01-01T00:00:00+03:00|{uuid.uuid4()}")
    r = await client.get("/trades", params={"cursor": cursor})
    assert r.status_code == 200
    assert r.json() == {"items": [], "next_cursor": None}


async def test_too_long_cursor_is_422(client, assets, market):
    await login(client)
    r = await client.get("/trades", params={"cursor": "a" * 201})
    assert r.status_code == 422


async def test_valid_cursor_pagination_still_works(client, assets, market):
    await login(client)
    for qty in ("0.01", "0.02"):
        assert (await order(client, quantity=qty)).status_code == 201

    r1 = await client.get("/trades", params={"limit": 1})
    assert r1.status_code == 200
    page1 = r1.json()
    assert [t["quantity"] for t in page1["items"]] == ["0.02000000"]
    assert page1["next_cursor"]

    r2 = await client.get("/trades", params={"limit": 1, "cursor": page1["next_cursor"]})
    assert r2.status_code == 200
    page2 = r2.json()
    assert [t["quantity"] for t in page2["items"]] == ["0.01000000"]
    assert page2["next_cursor"] is None
