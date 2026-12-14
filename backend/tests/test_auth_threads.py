"""Argon2id şifre işlemlerinin event loop dışında (thread havuzunda) çalıştığını doğrular."""

import threading

from app.auth.security import hash_password as real_hash_password
from app.auth.security import verify_password as real_verify_password


async def test_register_and_login_run_argon2_off_event_loop(client, monkeypatch) -> None:
    loop_thread = threading.get_ident()
    hash_threads: list[int] = []
    verify_threads: list[int] = []

    def tracked_hash(password: str) -> str:
        hash_threads.append(threading.get_ident())
        return real_hash_password(password)

    def tracked_verify(password_hash: str | None, password: str) -> bool:
        verify_threads.append(threading.get_ident())
        return real_verify_password(password_hash, password)

    monkeypatch.setattr("app.auth.router.hash_password", tracked_hash)
    monkeypatch.setattr("app.auth.router.verify_password", tracked_verify)

    payload = {"email": "thread-test@example.com", "password": "guclu-sifre-123"}

    res_register = await client.post("/auth/register", json=payload)
    assert res_register.status_code == 201
    assert len(hash_threads) >= 1
    assert all(tid != loop_thread for tid in hash_threads)

    res_login = await client.post("/auth/login", json=payload)
    assert res_login.status_code == 200
    assert len(verify_threads) >= 1
    assert all(tid != loop_thread for tid in verify_threads)


async def test_login_wrong_password_runs_verify_off_event_loop(client, monkeypatch) -> None:
    loop_thread = threading.get_ident()
    verify_threads: list[int] = []

    def tracked_verify(password_hash: str | None, password: str) -> bool:
        verify_threads.append(threading.get_ident())
        return real_verify_password(password_hash, password)

    monkeypatch.setattr("app.auth.router.verify_password", tracked_verify)

    email = "wrong-pass@example.com"
    res_register = await client.post(
        "/auth/register", json={"email": email, "password": "dogru-sifre-123"}
    )
    assert res_register.status_code == 201

    res_login = await client.post(
        "/auth/login", json={"email": email, "password": "yanlis-sifre-456"}
    )
    assert res_login.status_code == 401
    assert len(verify_threads) >= 1
    assert all(tid != loop_thread for tid in verify_threads)
