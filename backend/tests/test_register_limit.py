"""Kayıt hız sınırı ve Argon2'nin ayrı iş parçacığı havuzunda çalışması (issue #81)."""

import threading
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import hash_password as real_hash_password
from app.auth.security import verify_password as real_verify_password
from app.db import SessionLocal, get_session
from app.main import app
from app.ratelimit import register_limiter


async def test_register_rate_limit_returns_429_with_retry_after(client, monkeypatch) -> None:
    monkeypatch.setattr(register_limiter, "limit", 2)

    for i in range(2):
        res = await client.post(
            "/auth/register",
            json={"email": f"limit-{i}@example.com", "password": "guclu-sifre-123"},
        )
        assert res.status_code == 201

    blocked = await client.post(
        "/auth/register",
        json={"email": "limit-2@example.com", "password": "guclu-sifre-123"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "TOO_MANY_REQUESTS"
    assert "retry-after" in blocked.headers
    assert int(blocked.headers["retry-after"]) >= 1


async def test_argon2_runs_in_dedicated_thread_pool(client, monkeypatch) -> None:
    hash_thread_names: list[str] = []
    verify_thread_names: list[str] = []

    def tracked_hash(password: str) -> str:
        hash_thread_names.append(threading.current_thread().name)
        return real_hash_password(password)

    def tracked_verify(password_hash: str | None, password: str) -> bool:
        verify_thread_names.append(threading.current_thread().name)
        return real_verify_password(password_hash, password)

    monkeypatch.setattr("app.auth.router.hash_password", tracked_hash)
    monkeypatch.setattr("app.auth.router.verify_password", tracked_verify)

    payload = {"email": "argon2-pool@example.com", "password": "guclu-sifre-123"}

    res_register = await client.post("/auth/register", json=payload)
    assert res_register.status_code == 201
    assert len(hash_thread_names) == 1
    assert hash_thread_names[0].startswith("argon2")

    res_login = await client.post("/auth/login", json=payload)
    assert res_login.status_code == 200
    assert len(verify_thread_names) == 1
    assert verify_thread_names[0].startswith("argon2")


async def test_register_rate_limit_skips_argon2_on_429(client, monkeypatch) -> None:
    monkeypatch.setattr(register_limiter, "limit", 2)
    hash_calls = 0

    def counted_hash(password: str) -> str:
        nonlocal hash_calls
        hash_calls += 1
        return real_hash_password(password)

    monkeypatch.setattr("app.auth.router.hash_password", counted_hash)

    for i in range(2):
        res = await client.post(
            "/auth/register",
            json={"email": f"skip-argon2-{i}@example.com", "password": "guclu-sifre-123"},
        )
        assert res.status_code == 201
    assert hash_calls == 2

    blocked = await client.post(
        "/auth/register",
        json={"email": "skip-argon2-2@example.com", "password": "guclu-sifre-123"},
    )
    assert blocked.status_code == 429
    assert hash_calls == 2


async def test_login_releases_db_transaction_before_argon2(client, monkeypatch) -> None:
    payload = {"email": "login-tx@example.com", "password": "guclu-sifre-123"}
    res_register = await client.post("/auth/register", json=payload)
    assert res_register.status_code == 201

    captured_sessions: list[AsyncSession] = []
    in_transaction_during_verify: list[bool] = []

    async def tracked_session() -> AsyncIterator[AsyncSession]:
        async with SessionLocal() as session:
            captured_sessions.append(session)
            yield session

    def tracked_verify(password_hash: str | None, password: str) -> bool:
        assert len(captured_sessions) == 1
        in_transaction_during_verify.append(captured_sessions[0].in_transaction())
        return real_verify_password(password_hash, password)

    monkeypatch.setitem(app.dependency_overrides, get_session, tracked_session)
    monkeypatch.setattr("app.auth.router.verify_password", tracked_verify)

    res_login = await client.post("/auth/login", json=payload)
    assert res_login.status_code == 200
    assert res_login.json()["email"] == payload["email"]
    assert in_transaction_during_verify == [False]
