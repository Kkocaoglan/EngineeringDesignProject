"""Tetikleyici motor, fiyat alarmı uçları, SSE olayları ve net_deposits testleri (K3 · #126).

Tamamı internetsiz ve FakeClock ile çalışır; canlı Binance kullanılmaz.
Kabul koşulları:
1. Alarm CRUD: POST /alerts, GET /alerts (aktifler + son 20 tetiklenen), DELETE /alerts/{id},
   sahiplik (başkasının alarmı 404), maks 20 aktif (422 TOO_MANY_ALERTS), bilinmeyen sembol
   (422 FILTER_VIOLATION), CSRF origin kontrolü (403 BAD_ORIGIN).
2. Fiyat eşiği geçince alarm tam bir kez tetiklenir, ikinci turda tekrar tetiklenmez.
3. Fiyat bayatken eşik geçilse bile ne alarm ne emir tetiklenir.
4. LIMIT BUY (ask <= limit_price), LIMIT SELL (bid >= limit_price) ve STOP SELL (bid <= stop_price)
   koşul tutunca fill_open_order çağrılır; tutmayınca çağrılmaz.
5. Başka kullanıcının alert_triggered veya order_updated SSE olayı bana gelmez.
6. Bir emirde hata çıkınca diğer emirler işlenir ve tetikleyici görev çalışmaya devam eder.
7. GET /portfolio ve portfolio_updated net_deposits (INITIAL + DEPOSIT - WITHDRAW) döner.
"""

import asyncio
import json
import uuid
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db import SessionLocal
from app.main import app
from app.market.guard import QuoteGuard
from app.market.provider import QuoteStore
from app.models import Account, CashEntry, Order, PriceAlert
from app.orders.quotes import Quote, QuoteSource, QuoteStale
from app.portfolio.router import get_portfolio_clock
from app.stream.broadcaster import notify_alert_triggered, notify_order_updated
from app.stream.router import generate_stream_events
from app.triggers.engine import process_triggers_once, run_trigger_loop
from tests.fake_clock import FakeClock

NOW = datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)
PASSWORD = "guclu-sifre-123"


def _make_quote(
    symbol: str,
    bid: str,
    ask: str,
    received_at: datetime,
) -> Quote:
    return Quote(
        symbol=symbol,
        bid=Decimal(bid),
        ask=Decimal(ask),
        bid_qty=Decimal("10"),
        ask_qty=Decimal("10"),
        received_at=received_at,
    )


async def _register_and_login(client: AsyncClient, email: str) -> uuid.UUID:
    r_reg = await client.post("/auth/register", json={"email": email, "password": PASSWORD})
    assert r_reg.status_code == 201
    r_log = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r_log.status_code == 200
    return uuid.UUID(r_reg.json()["id"])


async def _get_account_id(user_id: uuid.UUID) -> uuid.UUID:
    async with SessionLocal() as session:
        return (
            await session.execute(select(Account.id).where(Account.user_id == user_id))
        ).scalar_one()


async def _insert_open_order(
    account_id: uuid.UUID,
    *,
    symbol: str,
    side: str,
    order_type: str,
    quantity: str = "0.01000000",
    limit_price: str | None = None,
    stop_price: str | None = None,
) -> uuid.UUID:
    order_id = uuid.uuid4()
    async with SessionLocal() as session:
        async with session.begin():
            session.add(
                Order(
                    id=order_id,
                    account_id=account_id,
                    idempotency_key=uuid.uuid4(),
                    request_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    symbol=symbol,
                    side=side,
                    order_type=order_type,
                    requested_quantity=Decimal(quantity),
                    limit_price=Decimal(limit_price) if limit_price is not None else None,
                    stop_price=Decimal(stop_price) if stop_price is not None else None,
                    status="OPEN",
                    response={"order_id": str(order_id), "status": "OPEN"},
                )
            )
    return order_id


def _parse_sse_chunk(chunk: str) -> tuple[str, Any]:
    event_name = ""
    data_str = ""
    for line in chunk.strip().splitlines():
        if line.startswith("event: "):
            event_name = line[7:].strip()
        elif line.startswith("data: "):
            data_str = line[6:].strip()
    return event_name, json.loads(data_str)


# ---------------------------------------------------------------------------
# 1. Alarm uçları: POST /alerts, GET /alerts, DELETE /alerts/{id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_alerts_crud_limits_ownership_and_origin_check(client):
    # Giriş olmadan 401
    assert (await client.get("/alerts")).status_code == 401

    user_a = await _register_and_login(client, "alert-a@example.com")

    # Bilinmeyen sembol -> 422 FILTER_VIOLATION
    r_bad_sym = await client.post(
        "/alerts",
        json={"symbol": "PEPEUSDT", "direction": "ABOVE", "price": "1.50"},
    )
    assert r_bad_sym.status_code == 422
    assert r_bad_sym.json()["error"]["code"] == "FILTER_VIOLATION"

    # Sıfır veya float fiyat -> 422 VALIDATION_ERROR
    r_zero = await client.post(
        "/alerts",
        json={"symbol": "BTCUSDT", "direction": "ABOVE", "price": "0"},
    )
    assert r_zero.status_code == 422
    assert r_zero.json()["error"]["code"] == "VALIDATION_ERROR"

    r_float = await client.post(
        "/alerts",
        json={"symbol": "BTCUSDT", "direction": "ABOVE", "price": 100000.5},
    )
    assert r_float.status_code == 422

    # Yabancı Origin -> 403 BAD_ORIGIN (CSRF)
    r_csrf = await client.post(
        "/alerts",
        headers={"Origin": "https://evil.example"},
        json={"symbol": "BTCUSDT", "direction": "ABOVE", "price": "105000.00"},
    )
    assert r_csrf.status_code == 403
    assert r_csrf.json()["error"]["code"] == "BAD_ORIGIN"

    # 20 aktif alarm oluştur -> hepsi 201
    created_ids: list[str] = []
    for i in range(20):
        resp = await client.post(
            "/alerts",
            json={"symbol": "BTCUSDT", "direction": "ABOVE", "price": f"{105000 + i}.00"},
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["status"] == "ACTIVE"
        assert body["triggered_at"] is None
        assert body["triggered_price"] is None
        created_ids.append(body["id"])

    # 21. aktif alarm -> 422 TOO_MANY_ALERTS
    r_21 = await client.post(
        "/alerts",
        json={"symbol": "BTCUSDT", "direction": "ABOVE", "price": "110000.00"},
    )
    assert r_21.status_code == 422
    assert r_21.json()["error"]["code"] == "TOO_MANY_ALERTS"

    # Sahiplik: başka kullanıcı A'nın alarmını silemez (404 ALERT_NOT_FOUND)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client_b:
        await _register_and_login(client_b, "alert-b@example.com")
        r_other = await client_b.delete(f"/alerts/{created_ids[0]}")
        assert r_other.status_code == 404
        assert r_other.json()["error"]["code"] == "ALERT_NOT_FOUND"
        r_missing = await client_b.delete(f"/alerts/{uuid.uuid4()}")
        assert r_missing.status_code == 404
        assert r_missing.json()["error"]["code"] == "ALERT_NOT_FOUND"

    # A kendi alarmını iptal eder -> 200 CANCELLED, artık 19 aktif var -> yenisi açılabilir
    r_del = await client.delete(f"/alerts/{created_ids[0]}")
    assert r_del.status_code == 200
    assert r_del.json()["status"] == "CANCELLED"

    # GET /alerts sıralaması: önce ACTIVE alarmlar, sonra son 20 TRIGGERED alarm
    acct_a = await _get_account_id(user_a)
    async with SessionLocal() as session:
        async with session.begin():
            for i in range(25):
                session.add(
                    PriceAlert(
                        account_id=acct_a,
                        symbol="ETHUSDT",
                        direction="BELOW",
                        price=Decimal("3000"),
                        status="TRIGGERED",
                        triggered_at=NOW + timedelta(seconds=i),
                        triggered_price=Decimal("2995"),
                    )
                )

    r_list = await client.get("/alerts")
    assert r_list.status_code == 200
    items = r_list.json()
    active_items = [a for a in items if a["status"] == "ACTIVE"]
    triggered_items = [a for a in items if a["status"] == "TRIGGERED"]
    assert len(active_items) == 19
    assert len(triggered_items) == 20  # 25 yerine yalnızca son 20 tetiklenen
    assert items[:19] == active_items  # Önce aktifler
    assert items[19:] == triggered_items  # Sonra tetiklenenler


# ---------------------------------------------------------------------------
# 2. Alarm bir kez tetiklenir, ikinci turda tekrar tetiklenmez
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_alert_triggers_once_and_does_not_retrigger(client):
    user_id = await _register_and_login(client, "once@example.com")
    r_above = await client.post(
        "/alerts",
        json={"symbol": "BTCUSDT", "direction": "ABOVE", "price": "100000.00"},
    )
    r_below = await client.post(
        "/alerts",
        json={"symbol": "ETHUSDT", "direction": "BELOW", "price": "3000.00"},
    )
    assert r_above.status_code == 201 and r_below.status_code == 201

    clock = FakeClock(NOW)
    store = QuoteStore()
    store.update(_make_quote("BTCUSDT", bid="99500.00", ask="99510.00", received_at=clock.now()))
    store.update(_make_quote("ETHUSDT", bid="3100.00", ask="3105.00", received_at=clock.now()))
    guard = QuoteGuard(store=store, clock=clock, stale_seconds=5, symbols=["BTCUSDT", "ETHUSDT"])

    sent_alerts: list[tuple[uuid.UUID, dict[str, Any]]] = []

    # Eşik henüz geçilmedi -> 0 tetikleme
    a_cnt, o_cnt = await process_triggers_once(
        quotes=guard,
        clock=clock,
        symbols=["BTCUSDT", "ETHUSDT"],
        on_alert_triggered=lambda uid, payload: sent_alerts.append((uid, payload)),
    )
    assert (a_cnt, o_cnt) == (0, 0)
    assert sent_alerts == []

    # İki eşik de geçilir (ABOVE: bid >= 100000, BELOW: bid <= 3000) -> tam 2 tetikleme
    clock.advance(1)
    store.update(_make_quote("BTCUSDT", bid="100050.00", ask="100060.00", received_at=clock.now()))
    store.update(_make_quote("ETHUSDT", bid="2990.00", ask="2995.00", received_at=clock.now()))

    a_cnt, _ = await process_triggers_once(
        quotes=guard,
        clock=clock,
        symbols=["BTCUSDT", "ETHUSDT"],
        on_alert_triggered=lambda uid, payload: sent_alerts.append((uid, payload)),
    )
    assert a_cnt == 2
    assert len(sent_alerts) == 2
    by_sym = {payload["symbol"]: (uid, payload) for uid, payload in sent_alerts}
    assert by_sym["BTCUSDT"][0] == user_id
    assert by_sym["BTCUSDT"][1]["status"] == "TRIGGERED"
    assert by_sym["BTCUSDT"][1]["triggered_price"] == "100050.00000000"
    assert by_sym["ETHUSDT"][1]["triggered_price"] == "2990.00000000"

    # İkinci turda aynı fiyatla tekrar tetiklenmemeli!
    clock.advance(1)
    store.update(_make_quote("BTCUSDT", bid="100200.00", ask="100210.00", received_at=clock.now()))
    store.update(_make_quote("ETHUSDT", bid="2950.00", ask="2955.00", received_at=clock.now()))
    a_cnt2, _ = await process_triggers_once(
        quotes=guard,
        clock=clock,
        symbols=["BTCUSDT", "ETHUSDT"],
        on_alert_triggered=lambda uid, payload: sent_alerts.append((uid, payload)),
    )
    assert a_cnt2 == 0
    assert len(sent_alerts) == 2


# ---------------------------------------------------------------------------
# 3. Bayat fiyatla ne alarm ne emir tetiklenir
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stale_quote_never_triggers_alerts_or_orders(client):
    user_id = await _register_and_login(client, "stale@example.com")
    account_id = await _get_account_id(user_id)

    resp = await client.post(
        "/alerts",
        json={"symbol": "BTCUSDT", "direction": "ABOVE", "price": "99000.00"},
    )
    assert resp.status_code == 201
    await _insert_open_order(
        account_id,
        symbol="BTCUSDT",
        side="BUY",
        order_type="LIMIT",
        limit_price="105000.00",
    )

    clock = FakeClock(NOW)
    store = QuoteStore()
    # Fiyat hem alarmı (bid 100000 >= 99000) hem limit buy'ı (ask 100010 <= 105000) karşılıyor
    store.update(_make_quote("BTCUSDT", bid="100000.00", ask="100010.00", received_at=clock.now()))
    guard = QuoteGuard(store=store, clock=clock, stale_seconds=5, symbols=["BTCUSDT"])

    # Ama 6 saniye geçti -> fiyat bayat!
    clock.advance(6)
    assert guard.is_tradeable("BTCUSDT") is False

    fill_calls: list[uuid.UUID] = []
    alert_calls: list[dict[str, Any]] = []

    async def fake_fill(
        _session: AsyncSession, order_id: uuid.UUID, _quotes: QuoteSource
    ) -> dict[str, Any]:
        fill_calls.append(order_id)
        return {"order_id": str(order_id), "status": "FILLED"}

    a_cnt, o_cnt = await process_triggers_once(
        quotes=guard,
        clock=clock,
        symbols=["BTCUSDT"],
        fill_order_fn=fake_fill,
        on_alert_triggered=lambda _uid, p: alert_calls.append(p),
    )
    assert (a_cnt, o_cnt) == (0, 0)
    assert fill_calls == []
    assert alert_calls == []


# ---------------------------------------------------------------------------
# 4. LIMIT BUY, LIMIT SELL ve STOP SELL tetikleme koşulları
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_limit_buy_limit_sell_and_stop_sell_trigger_conditions(client):
    user_id = await _register_and_login(client, "orders-trig@example.com")
    account_id = await _get_account_id(user_id)

    # LIMIT BUY: ask <= 100000 iken tetiklenmeli
    limit_buy_id = await _insert_open_order(
        account_id, symbol="BTCUSDT", side="BUY", order_type="LIMIT", limit_price="100000.00"
    )
    # LIMIT SELL: bid >= 102000 iken tetiklenmeli
    limit_sell_id = await _insert_open_order(
        account_id, symbol="BTCUSDT", side="SELL", order_type="LIMIT", limit_price="102000.00"
    )
    # STOP SELL: bid <= 95000 iken tetiklenmeli
    stop_sell_id = await _insert_open_order(
        account_id, symbol="ETHUSDT", side="SELL", order_type="STOP", stop_price="95000.00"
    )

    clock = FakeClock(NOW)
    store = QuoteStore()
    guard = QuoteGuard(store=store, clock=clock, stale_seconds=5, symbols=["BTCUSDT", "ETHUSDT"])

    filled_ids: list[uuid.UUID] = []
    order_events: list[tuple[uuid.UUID, dict[str, Any]]] = []

    async def fake_fill(
        _session: AsyncSession, order_id: uuid.UUID, _quotes: QuoteSource
    ) -> dict[str, Any]:
        filled_ids.append(order_id)
        return {"order_id": str(order_id), "status": "FILLED"}

    # Koşullar tutmuyor: BTC bid=99995, ask=100005 (ask > 100000!), ETH bid=96000 (bid > 95000)
    store.update(_make_quote("BTCUSDT", bid="99995.00", ask="100005.00", received_at=clock.now()))
    store.update(_make_quote("ETHUSDT", bid="96000.00", ask="96010.00", received_at=clock.now()))
    await process_triggers_once(
        quotes=guard,
        clock=clock,
        symbols=["BTCUSDT", "ETHUSDT"],
        fill_order_fn=fake_fill,
        on_order_updated=lambda uid, p: order_events.append((uid, p)),
    )
    assert filled_ids == []
    assert order_events == []

    # LIMIT BUY (ask=100000) ve STOP SELL (bid=95000) tetiklenir; LIMIT SELL tetiklenmez
    clock.advance(1)
    store.update(_make_quote("BTCUSDT", bid="99990.00", ask="100000.00", received_at=clock.now()))
    store.update(_make_quote("ETHUSDT", bid="95000.00", ask="95010.00", received_at=clock.now()))
    _, o_cnt = await process_triggers_once(
        quotes=guard,
        clock=clock,
        symbols=["BTCUSDT", "ETHUSDT"],
        fill_order_fn=fake_fill,
        on_order_updated=lambda uid, p: order_events.append((uid, p)),
    )
    assert o_cnt == 2
    assert set(filled_ids) == {limit_buy_id, stop_sell_id}
    assert all(uid == user_id for uid, _ in order_events)

    # Şimdi BTC bid=102000 -> LIMIT SELL tetiklenir
    filled_ids.clear()
    clock.advance(1)
    store.update(_make_quote("BTCUSDT", bid="102000.00", ask="102010.00", received_at=clock.now()))
    store.update(_make_quote("ETHUSDT", bid="96000.00", ask="96010.00", received_at=clock.now()))
    await process_triggers_once(
        quotes=guard,
        clock=clock,
        symbols=["BTCUSDT", "ETHUSDT"],
        fill_order_fn=fake_fill,
        on_order_updated=lambda uid, p: order_events.append((uid, p)),
    )
    assert filled_ids == [limit_sell_id]


# ---------------------------------------------------------------------------
# 5. Bir emirde hata çıkınca görev çalışmaya devam eder
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_order_error_is_isolated_and_trigger_loop_survives(client):
    user_id = await _register_and_login(client, "resilient@example.com")
    account_id = await _get_account_id(user_id)

    bad_order_id = await _insert_open_order(
        account_id, symbol="BTCUSDT", side="BUY", order_type="LIMIT", limit_price="105000.00"
    )
    good_order_id = await _insert_open_order(
        account_id, symbol="BTCUSDT", side="BUY", order_type="LIMIT", limit_price="105000.00"
    )

    clock = FakeClock(NOW)
    store = QuoteStore()
    store.update(_make_quote("BTCUSDT", bid="100000.00", ask="100010.00", received_at=clock.now()))
    guard = QuoteGuard(store=store, clock=clock, stale_seconds=5, symbols=["BTCUSDT"])

    good_calls = 0
    done_two_ticks = asyncio.Event()

    async def flaky_fill(
        _session: AsyncSession, order_id: uuid.UUID, _quotes: QuoteSource
    ) -> dict[str, Any]:
        nonlocal good_calls
        if order_id == bad_order_id:
            raise RuntimeError("beklenmeyen DB arızası")
        assert order_id == good_order_id
        good_calls += 1
        if good_calls >= 2:
            done_two_ticks.set()
        return {"order_id": str(order_id), "status": "FILLED"}

    task = asyncio.create_task(
        run_trigger_loop(
            interval_seconds=0.02,
            quotes=guard,
            clock=clock,
            symbols=["BTCUSDT"],
            fill_order_fn=flaky_fill,
        )
    )
    try:
        await asyncio.wait_for(done_two_ticks.wait(), timeout=2.0)
        assert good_calls >= 2  # İlk emir hata verse de ikinci emir ve sonraki turlar çalıştı
        assert not task.done()
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


# ---------------------------------------------------------------------------
# 6. SSE kullanıcı yalıtımı: başka kullanıcının olayı bana gelmez
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sse_alert_and_order_events_are_isolated_per_user(client):
    user_a = await _register_and_login(client, "sse-a@example.com")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client_b:
        user_b = await _register_and_login(client_b, "sse-b@example.com")

    clock = FakeClock(NOW)
    store = QuoteStore()
    store.update(_make_quote("BTCUSDT", bid="100000.00", ask="100010.00", received_at=clock.now()))
    settings = Settings(
        database_url="postgresql+asyncpg://app:x@127.0.0.1:5432/none",
        secret_key="test-secret-key-at-least-32-characters-long",
        symbols="BTCUSDT",
        market_source="replay",
    )

    class _FakeProvider:
        is_connected = True

    gen_a = generate_stream_events(
        settings=settings,
        store=store,
        provider=_FakeProvider(),  # type: ignore[arg-type]
        clock=clock,
        interval_seconds=5.0,
        user_id=user_a,
    )
    gen_b = generate_stream_events(
        settings=settings,
        store=store,
        provider=_FakeProvider(),  # type: ignore[arg-type]
        clock=clock,
        interval_seconds=5.0,
        user_id=user_b,
    )

    try:
        # Her iki akıştan açılış olaylarını (market_status, quote, portfolio_updated) tüket
        for gen in (gen_a, gen_b):
            assert _parse_sse_chunk(await anext(gen))[0] == "market_status"
            assert _parse_sse_chunk(await anext(gen))[0] == "quote"
            assert _parse_sse_chunk(await anext(gen))[0] == "portfolio_updated"

        # Yalnızca A'ya alarm ve emir olayı gönder
        task_a_1 = asyncio.create_task(anext(gen_a))
        task_b_wait = asyncio.create_task(anext(gen_b))
        await asyncio.sleep(0.02)

        alert_payload = {"id": str(uuid.uuid4()), "symbol": "BTCUSDT", "status": "TRIGGERED"}
        order_payload = {"order_id": str(uuid.uuid4()), "symbol": "BTCUSDT", "status": "FILLED"}
        notify_alert_triggered(user_a, alert_payload)
        notify_order_updated(user_a, order_payload)

        ev1_name, ev1_data = _parse_sse_chunk(await asyncio.wait_for(task_a_1, timeout=1.0))
        ev2_name, ev2_data = _parse_sse_chunk(await asyncio.wait_for(anext(gen_a), timeout=1.0))
        assert (ev1_name, ev1_data) == ("alert_triggered", alert_payload)
        assert (ev2_name, ev2_data) == ("order_updated", order_payload)

        # B kullanıcısı A'nın olaylarını ALMAMALI
        await asyncio.sleep(0.05)
        assert not task_b_wait.done()
        task_b_wait.cancel()
        with suppress(asyncio.CancelledError):
            await task_b_wait
    finally:
        await gen_a.aclose()
        await gen_b.aclose()


# ---------------------------------------------------------------------------
# 7. GET /portfolio ve portfolio_updated içinde net_deposits
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_portfolio_and_sse_include_net_deposits(client):
    user_id = await _register_and_login(client, "netdep@example.com")
    account_id = await _get_account_id(user_id)

    # INITIAL 10000 + DEPOSIT 500 - WITHDRAW 200 = 10300.00000000
    async with SessionLocal() as session:
        async with session.begin():
            session.add(
                CashEntry(
                    account_id=account_id,
                    amount=Decimal("500.00000000"),
                    kind="DEPOSIT",
                    idempotency_key=uuid.uuid4(),
                    request_hash="a" * 64,
                )
            )
            session.add(
                CashEntry(
                    account_id=account_id,
                    amount=Decimal("-200.00000000"),
                    kind="WITHDRAW",
                    idempotency_key=uuid.uuid4(),
                    request_hash="b" * 64,
                )
            )
            acct = await session.get(Account, account_id)
            assert acct is not None
            acct.cash = Decimal("10300.00000000")

    clock = FakeClock(NOW)
    app.dependency_overrides[get_portfolio_clock] = lambda: clock
    try:
        resp = await client.get("/portfolio")
        assert resp.status_code == 200
        body = resp.json()
        assert body["cash"] == "10300.00000000"
        assert body["net_deposits"] == "10300.00000000"

        # SSE portfolio_updated de aynı net_deposits değerini içermeli
        store = QuoteStore()
        store.update(
            _make_quote("BTCUSDT", bid="100000.00", ask="100010.00", received_at=clock.now())
        )
        settings = Settings(
            database_url="postgresql+asyncpg://app:x@127.0.0.1:5432/none",
            secret_key="test-secret-key-at-least-32-characters-long",
            symbols="BTCUSDT",
            market_source="replay",
        )

        class _FakeProvider:
            is_connected = True

        gen = generate_stream_events(
            settings=settings,
            store=store,
            provider=_FakeProvider(),  # type: ignore[arg-type]
            clock=clock,
            interval_seconds=0,
            user_id=user_id,
        )
        try:
            await anext(gen)  # market_status
            await anext(gen)  # quote
            ev_name, pf_data = _parse_sse_chunk(await anext(gen))
            assert ev_name == "portfolio_updated"
            assert pf_data["net_deposits"] == "10300.00000000"
        finally:
            await gen.aclose()
    finally:
        app.dependency_overrides.pop(get_portfolio_clock, None)


# ---------------------------------------------------------------------------
# 8. K1 inceleme doğrulamaları: 409 ALERT_NOT_ACTIVE, yazma anı tazelik, gerçek fill & OpenAPI
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cancel_triggered_or_cancelled_alert_returns_409_and_preserves_history(client):
    """TRIGGERED veya CANCELLED alarm iptal edilemez (409 ALERT_NOT_ACTIVE), geçmişi korunur."""
    await _register_and_login(client, "cancel409@example.com")
    r_create = await client.post(
        "/alerts",
        json={"symbol": "BTCUSDT", "direction": "ABOVE", "price": "100000.00"},
    )
    assert r_create.status_code == 201
    alert_id = r_create.json()["id"]

    clock = FakeClock(NOW)
    store = QuoteStore()
    store.update(_make_quote("BTCUSDT", bid="100100.00", ask="100110.00", received_at=clock.now()))
    guard = QuoteGuard(store=store, clock=clock, stale_seconds=5, symbols=["BTCUSDT"])

    a_cnt, _ = await process_triggers_once(quotes=guard, clock=clock, symbols=["BTCUSDT"])
    assert a_cnt == 1

    # Tetiklenmiş alarmı iptal denemesi -> 409 ALERT_NOT_ACTIVE
    r_del = await client.delete(f"/alerts/{alert_id}")
    assert r_del.status_code == 409
    assert r_del.json()["error"]["code"] == "ALERT_NOT_ACTIVE"

    # Alarm hâlâ TRIGGERED ve triggered_at/triggered_price korunmuş olmalı
    items = (await client.get("/alerts")).json()
    matched = [a for a in items if a["id"] == alert_id]
    assert len(matched) == 1
    assert matched[0]["status"] == "TRIGGERED"
    assert matched[0]["triggered_price"] == "100100.00000000"
    assert matched[0]["triggered_at"] is not None

    # İkinci kez iptal edilen ACTIVE alarm da 409 ALERT_NOT_ACTIVE döner
    r2 = await client.post(
        "/alerts",
        json={"symbol": "BTCUSDT", "direction": "BELOW", "price": "90000.00"},
    )
    aid2 = r2.json()["id"]
    assert (await client.delete(f"/alerts/{aid2}")).status_code == 200
    r2_again = await client.delete(f"/alerts/{aid2}")
    assert r2_again.status_code == 409
    assert r2_again.json()["error"]["code"] == "ALERT_NOT_ACTIVE"


@pytest.mark.asyncio
async def test_alert_freshness_rechecked_at_write_time_prevents_stale_trigger(client):
    """Tur başında taze olan fiyat, kilit alınıp yazma anında bayatlarsa alarm tetiklenmez."""
    await _register_and_login(client, "recheck@example.com")
    r = await client.post(
        "/alerts",
        json={"symbol": "BTCUSDT", "direction": "ABOVE", "price": "100000.00"},
    )
    assert r.status_code == 201
    alert_id = r.json()["id"]

    clock = FakeClock(NOW)
    calls = 0

    class _TurnStaleOnSecondRead:
        def get_tradeable_quote(self, symbol: str) -> Quote:
            nonlocal calls
            calls += 1
            if calls == 1:
                return _make_quote(symbol, bid="100500.00", ask="100510.00", received_at=NOW)
            raise QuoteStale("Yazma anında fiyat bayatladı")

    sent: list[dict[str, Any]] = []
    a_cnt, _ = await process_triggers_once(
        quotes=_TurnStaleOnSecondRead(),
        clock=clock,
        symbols=["BTCUSDT"],
        on_alert_triggered=lambda _uid, p: sent.append(p),
    )
    assert a_cnt == 0
    assert sent == []
    assert calls == 2

    items = (await client.get("/alerts")).json()
    assert items[0]["id"] == alert_id
    assert items[0]["status"] == "ACTIVE"


@pytest.mark.asyncio
async def test_trigger_engine_fills_real_limit_buy_order_end_to_end(client, assets):
    """Gerçek fill_open_order (#125) ile uçtan uca: OPEN LIMIT BUY -> tetik -> FILLED + SSE."""
    user_id = await _register_and_login(client, "e2e-limit@example.com")
    r_open = await client.post(
        "/orders",
        headers={"Idempotency-Key": str(uuid.uuid4())},
        json={
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "LIMIT",
            "quantity": "0.01",
            "limit_price": "100000.00",
        },
    )
    assert r_open.status_code == 201
    order_id = r_open.json()["order_id"]

    clock = FakeClock(NOW)
    store = QuoteStore()
    store.update(_make_quote("BTCUSDT", bid="99900.00", ask="99950.00", received_at=clock.now()))
    guard = QuoteGuard(store=store, clock=clock, stale_seconds=5, symbols=["BTCUSDT"])

    events: list[tuple[uuid.UUID, dict[str, Any]]] = []
    _, o_cnt = await process_triggers_once(
        quotes=guard,
        clock=clock,
        symbols=["BTCUSDT"],
        on_order_updated=lambda uid, p: events.append((uid, p)),
    )
    assert o_cnt == 1
    assert len(events) == 1
    assert events[0][0] == user_id
    assert events[0][1]["order_id"] == order_id
    assert events[0][1]["status"] == "FILLED"
    assert events[0][1]["trade_id"] is not None


def test_portfolio_out_openapi_requires_net_deposits():
    """PortfolioOut şemasında net_deposits zorunlu (required) alan olarak yer almalı."""
    app.openapi_schema = None
    schema = app.openapi()
    pf_schema = schema["components"]["schemas"]["PortfolioOut"]
    assert "net_deposits" in pf_schema.get("required", [])

