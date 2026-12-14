"""/me nakit biçimi testleri (Issue #87)."""

from sqlalchemy import text

from app.db import engine

EMAIL = "ayse@example.com"
PASSWORD = "guclu-sifre-123"


async def test_me_formats_zero_and_small_cash_without_scientific_notation(client):
    assert (
        await client.post("/auth/register", json={"email": EMAIL, "password": PASSWORD})
    ).status_code == 201
    assert (
        await client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD})
    ).status_code == 200

    async with engine.begin() as conn:
        await conn.execute(text("UPDATE accounts SET cash = 0"))

    r = await client.get("/me")
    assert r.status_code == 200
    assert r.json()["cash"] == "0.00000000"

    async with engine.begin() as conn:
        await conn.execute(text("UPDATE accounts SET cash = 0.0000004"))

    r = await client.get("/me")
    assert r.status_code == 200
    assert r.json()["cash"] == "0.00000040"
