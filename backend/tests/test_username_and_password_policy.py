"""Kullanıcı adı (username) desteği ve şifre gücü doğrulaması testleri (Issue #184)."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import engine

PASSWORD = "GucluSifre123"


async def test_register_login_and_me_return_username(client):
    res_reg = await client.post(
        "/auth/register",
        json={"email": "arda@example.com", "password": PASSWORD, "username": "Arda_K1"},
    )
    assert res_reg.status_code == 201
    assert res_reg.json()["username"] == "Arda_K1"

    res_login = await client.post(
        "/auth/login",
        json={"email": "arda@example.com", "password": PASSWORD},
    )
    assert res_login.status_code == 200
    assert res_login.json()["username"] == "Arda_K1"

    res_me = await client.get("/me")
    assert res_me.status_code == 200
    assert res_me.json()["username"] == "Arda_K1"


async def test_register_trims_username_whitespace(client):
    res = await client.post(
        "/auth/register",
        json={"email": "trim@example.com", "password": PASSWORD, "username": "  Arda.99  "},
    )
    assert res.status_code == 201
    assert res.json()["username"] == "Arda.99"


@pytest.mark.parametrize(
    "username_payload",
    [{}, {"username": None}, {"username": ""}, {"username": "   "}],
)
async def test_register_without_username_sets_null_and_allows_multiple(client, username_payload):
    for idx in range(2):
        email = f"nouser-{idx}-{uuid.uuid4().hex[:6]}@example.com"
        res = await client.post(
            "/auth/register",
            json={"email": email, "password": PASSWORD, **username_payload},
        )
        assert res.status_code == 201
        assert res.json()["username"] is None

        login = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert login.status_code == 200
        assert login.json()["username"] is None

        me = await client.get("/me")
        assert me.status_code == 200
        assert me.json()["username"] is None
        await client.post("/auth/logout")


async def test_duplicate_username_case_insensitive_returns_409_and_rolls_back(client):
    first = await client.post(
        "/auth/register",
        json={"email": "ilk@example.com", "password": PASSWORD, "username": "Arda_K1"},
    )
    assert first.status_code == 201

    second = await client.post(
        "/auth/register",
        json={"email": "ikinci@example.com", "password": PASSWORD, "username": "arda_k1"},
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "USERNAME_TAKEN"

    async with engine.connect() as conn:
        n_users = (await conn.execute(text("SELECT count(*) FROM users"))).scalar_one()
        n_acc = (await conn.execute(text("SELECT count(*) FROM accounts"))).scalar_one()
        n_ent = (await conn.execute(text("SELECT count(*) FROM cash_entries"))).scalar_one()
    assert (n_users, n_acc, n_ent) == (1, 1, 1)


async def test_duplicate_email_still_returns_409_email_taken(client):
    first = await client.post(
        "/auth/register",
        json={"email": "ayse@example.com", "password": PASSWORD, "username": "Ayse_01"},
    )
    assert first.status_code == 201

    second = await client.post(
        "/auth/register",
        json={"email": "ayse@example.com", "password": PASSWORD, "username": "Ayse_02"},
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "EMAIL_TAKEN"


@pytest.mark.parametrize(
    "bad_username",
    ["ab", "a" * 33, ".abc", "-abc", "_abc", "arda k", "arda@1", "çağrı"],
)
async def test_invalid_username_returns_422_without_echo(client, bad_username: str):
    res = await client.post(
        "/auth/register",
        json={"email": "valid@example.com", "password": PASSWORD, "username": bad_username},
    )
    assert res.status_code == 422
    body = res.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "username" in body["error"]["message"]
    assert bad_username not in res.text


@pytest.mark.parametrize(
    "weak_password",
    ["12345678", "abcdefgh", "ABCDEFGH", "!@#$%^&*", "        "],
)
async def test_weak_password_returns_422_without_echo(client, weak_password: str):
    res = await client.post(
        "/auth/register",
        json={"email": "weak@example.com", "password": weak_password},
    )
    assert res.status_code == 422
    body = res.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "password" in body["error"]["message"]
    assert "harf" in body["error"]["message"]
    assert "rakam" in body["error"]["message"]
    if weak_password.strip():
        assert weak_password not in res.text


@pytest.mark.parametrize("strong_password", ["şifre1234", "Guclu123", "1234567a"])
async def test_strong_password_is_accepted(client, strong_password: str):
    res = await client.post(
        "/auth/register",
        json={"email": f"strong-{uuid.uuid4().hex[:6]}@example.com", "password": strong_password},
    )
    assert res.status_code == 201


async def test_login_with_weak_or_short_password_still_returns_401(client):
    await client.post(
        "/auth/register",
        json={"email": "logincheck@example.com", "password": PASSWORD},
    )
    res = await client.post(
        "/auth/login",
        json={"email": "logincheck@example.com", "password": "x"},
    )
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_db_username_unique_case_insensitive_and_allows_multiple_nulls():
    async with engine.begin() as conn:
        for idx in range(2):
            await conn.execute(
                text(
                    "INSERT INTO users (id, email, username, password_hash) "
                    "VALUES (:id, :e, NULL, 'x')"
                ),
                {"id": uuid.uuid4(), "e": f"null-{idx}@test.com"},
            )
        await conn.execute(
            text(
                "INSERT INTO users (id, email, username, password_hash) "
                "VALUES (:id, 't1@test.com', 'trader1', 'x')"
            ),
            {"id": uuid.uuid4()},
        )

    with pytest.raises(IntegrityError, match="uq_users_username_lower"):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO users (id, email, username, password_hash) "
                    "VALUES (:id, 't2@test.com', 'TRADER1', 'x')"
                ),
                {"id": uuid.uuid4()},
            )


@pytest.mark.parametrize("bad_username", ["ab", "_bad", "bad space"])
async def test_db_username_format_constraint_enforced(bad_username: str):
    with pytest.raises(IntegrityError, match="ck_users_username_format"):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO users (id, email, username, password_hash) "
                    "VALUES (:id, :e, :u, 'x')"
                ),
                {"id": uuid.uuid4(), "e": f"{uuid.uuid4()}@test.com", "u": bad_username},
            )
