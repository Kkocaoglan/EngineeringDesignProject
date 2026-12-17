"""Tetiklenen fiyat alarmlarını temizleme ucu testleri (K3 · Issue #187).

Tamamı internetsiz ve FakeClock ile çalışır; canlı Binance kullanılmaz.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.db import SessionLocal
from app.market.guard import QuoteGuard
from app.market.provider import QuoteStore
from app.models import PriceAlert
from app.orders.quotes import Quote
from app.triggers.engine import process_triggers_once
from tests.fake_clock import FakeClock

NOW = datetime(2026, 12, 17, 0, 30, 0, tzinfo=UTC)
PASSWORD = "guclu-sifre-123"


def _make_quote(symbol: str, bid: str, ask: str, received_at: datetime = NOW) -> Quote:
    return Quote(
        symbol=symbol,
        bid=Decimal(bid),
        ask=Decimal(ask),
        bid_qty=Decimal("10"),
        ask_qty=Decimal("10"),
        received_at=received_at,
    )


async def _register_and_login(client: AsyncClient, email: str) -> None:
    r_reg = await client.post("/auth/register", json={"email": email, "password": PASSWORD})
    assert r_reg.status_code == 201
    r_log = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r_log.status_code == 200


@pytest.mark.asyncio
async def test_clear_triggered_requires_auth_and_csrf(client: AsyncClient):
    """Oturumsuz istekte 401, yabancı Origin ile 403 BAD_ORIGIN döner."""
    r_unauth = await client.delete("/alerts/triggered")
    assert r_unauth.status_code == 401
    assert r_unauth.json()["error"]["code"] == "NOT_AUTHENTICATED"

    await _register_and_login(client, "csrf-alerts@example.com")
    r_bad_origin = await client.delete(
        "/alerts/triggered",
        headers={"Origin": "https://kotu.example.com"},
    )
    assert r_bad_origin.status_code == 403
    assert r_bad_origin.json()["error"]["code"] == "BAD_ORIGIN"


@pytest.mark.asyncio
async def test_clear_triggered_only_clears_own_triggered_alerts(client: AsyncClient):
    """DELETE /alerts/triggered yalnızca giriş yapan kullanıcının TRIGGERED alarmlarını
    temizler; kendi ACTIVE alarmlarına ve başka kullanıcının alarmlarına dokunmaz."""
    # Kullanıcı 1: 2 tetiklenecek alarm + 1 aktif kalacak alarm
    await _register_and_login(client, "user1-clear@example.com")
    r1 = await client.post(
        "/alerts",
        json={"symbol": "BTCUSDT", "direction": "ABOVE", "price": "50000.00"},
    )
    r2 = await client.post(
        "/alerts",
        json={"symbol": "ETHUSDT", "direction": "BELOW", "price": "2000.00"},
    )
    r_active = await client.post(
        "/alerts",
        json={"symbol": "BTCUSDT", "direction": "ABOVE", "price": "999999.00"},
    )
    assert r1.status_code == r2.status_code == r_active.status_code == 201
    trig1_id = uuid.UUID(r1.json()["id"])
    trig2_id = uuid.UUID(r2.json()["id"])
    active_id = r_active.json()["id"]

    # Kullanıcı 2: 1 tetiklenecek alarm (başkasının alarmı etkilenmemeli)
    await client.post("/auth/logout")
    await _register_and_login(client, "user2-clear@example.com")
    r_other = await client.post(
        "/alerts",
        json={"symbol": "BTCUSDT", "direction": "ABOVE", "price": "50000.00"},
    )
    assert r_other.status_code == 201
    other_id = r_other.json()["id"]

    # Tetikleyici motoru tek tur çalıştır (FakeClock + taze fiyat)
    clock = FakeClock(NOW)
    store = QuoteStore()
    store.update(_make_quote("BTCUSDT", bid="51000.00", ask="51010.00"))
    store.update(_make_quote("ETHUSDT", bid="1900.00", ask="1905.00"))
    guard = QuoteGuard(
        store=store,
        clock=clock,
        stale_seconds=5,
        symbols=["BTCUSDT", "ETHUSDT"],
    )
    await process_triggers_once(
        session_factory=SessionLocal,
        quotes=guard,
        clock=clock,
        symbols=["BTCUSDT", "ETHUSDT"],
    )

    # Kullanıcı 1 ile tekrar giriş yap
    await client.post("/auth/logout")
    assert (
        await client.post(
            "/auth/login",
            json={"email": "user1-clear@example.com", "password": PASSWORD},
        )
    ).status_code == 200

    # Temizlik öncesi: 1 ACTIVE + 2 TRIGGERED
    before = (await client.get("/alerts")).json()
    assert len(before) == 3
    assert sum(1 for a in before if a["status"] == "ACTIVE") == 1
    assert sum(1 for a in before if a["status"] == "TRIGGERED") == 2

    # Tekil DELETE /alerts/{id} tetiklenen alarmda hâlâ 409 ALERT_NOT_ACTIVE döndürür
    r_single = await client.delete(f"/alerts/{trig1_id}")
    assert r_single.status_code == 409
    assert r_single.json()["error"]["code"] == "ALERT_NOT_ACTIVE"

    # Toplu temizleme: 2 tetiklenen alarmı temizler
    r_clear = await client.delete("/alerts/triggered")
    assert r_clear.status_code == 200
    assert r_clear.json() == {"cleared": 2}

    # GET /alerts artık yalnızca aktif alarmı döner
    after = (await client.get("/alerts")).json()
    assert [a["id"] for a in after] == [active_id]
    assert after[0]["status"] == "ACTIVE"

    # İdempotent: tekrar çağrılınca 0 döner
    r_clear_again = await client.delete("/alerts/triggered")
    assert r_clear_again.status_code == 200
    assert r_clear_again.json() == {"cleared": 0}

    # DB'de tetiklenme geçmişi (triggered_at / triggered_price) korunmuş, status CANCELLED olmuş
    async with SessionLocal() as session:
        rows = (
            await session.execute(select(PriceAlert).where(PriceAlert.id.in_([trig1_id, trig2_id])))
        ).scalars().all()
    assert len(rows) == 2
    for row in rows:
        assert row.status == "CANCELLED"
        assert row.triggered_at is not None
        assert row.triggered_price is not None

    # Kullanıcı 2'nin tetiklenen alarmına dokunulmamış olmalı
    await client.post("/auth/logout")
    assert (
        await client.post(
            "/auth/login",
            json={"email": "user2-clear@example.com", "password": PASSWORD},
        )
    ).status_code == 200
    other_alerts = (await client.get("/alerts")).json()
    assert len(other_alerts) == 1
    assert other_alerts[0]["id"] == other_id
    assert other_alerts[0]["status"] == "TRIGGERED"


@pytest.mark.asyncio
async def test_delete_single_active_alert_still_works_after_static_route(client: AsyncClient):
    """/alerts/triggered sabit yolu eklendikten sonra /alerts/{uuid} iptali ve 404 çalışır."""
    await _register_and_login(client, "route-order@example.com")
    r_create = await client.post(
        "/alerts",
        json={"symbol": "BTCUSDT", "direction": "ABOVE", "price": "999999.00"},
    )
    assert r_create.status_code == 201
    alert_id = r_create.json()["id"]

    r_cancel = await client.delete(f"/alerts/{alert_id}")
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "CANCELLED"

    r_missing = await client.delete(f"/alerts/{uuid.uuid4()}")
    assert r_missing.status_code == 404
    assert r_missing.json()["error"]["code"] == "ALERT_NOT_FOUND"
