"""Limit ve stop-zarar emirleri testleri (K1 · #125).

Gerçek PostgreSQL ve FakeQuoteSource kullanır (asla canlı Binance yok).
"""

import asyncio
import logging
import uuid
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text

from app.account.service import available_cash
from app.config import get_settings
from app.db import SessionLocal, engine
from app.errors import AppError
from app.main import app
from app.models import Account
from app.orders.quotes import get_quote_source
from app.orders.service import (
    OPEN_ORDER_FILL_ERROR_POLICY,
    OrderRequest,
    cancel_order,
    execute_order,
    fill_open_order,
)
from app.ratelimit import order_limiter
from app.reconcile import reconcile
from app.stream.broadcaster import subscribe_portfolio, subscribe_user_events
from tests.conftest import cash_of, count_rows

PASSWORD = "guclu-sifre-123"


@pytest.fixture
def market(quotes):
    app.dependency_overrides[get_quote_source] = lambda: quotes
    yield quotes
    app.dependency_overrides.pop(get_quote_source, None)


async def login(client, email="ayse@example.com") -> uuid.UUID:
    r_reg = await client.post("/auth/register", json={"email": email, "password": PASSWORD})
    assert r_reg.status_code == 201
    r = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200
    return uuid.UUID(r.json()["id"])


async def post_order(client, key=None, **body):
    payload = {"symbol": "BTCUSDT", "side": "BUY", "quantity": "0.05"} | body
    headers = {"Idempotency-Key": str(key or uuid.uuid4())}
    return await client.post("/orders", json=payload, headers=headers)


async def avail_of(uid: uuid.UUID) -> D:
    async with SessionLocal() as session:
        account = (await session.execute(
            select(Account).where(Account.user_id == uid)
        )).scalar_one()
        return await available_cash(session, account, get_settings().fee_rate)


async def run_order(uid: uuid.UUID, req: OrderRequest, quotes):
    async with SessionLocal() as session:
        return await execute_order(session, uid, req, quotes)


async def run_fill(order_id: uuid.UUID, quotes):
    async with SessionLocal() as session:
        return await fill_open_order(session, order_id, quotes)


async def run_cancel(uid: uuid.UUID, order_id: uuid.UUID):
    async with SessionLocal() as session:
        return await cancel_order(session, uid, order_id)


# --- LIMIT BUY oluşturma ve available_cash ---------------------------------------------------

async def test_limit_buy_creates_open_order_and_reserves_available_cash(client, assets, market):
    """LIMIT BUY → OPEN, nakit bakiye değişmez ama available_cash düşer; canlı fiyat gerekmez."""
    uid = await login(client)
    market.stale("BTCUSDT")  # fiyat bayatken bile açık emir verilebilir

    r = await post_order(client, type="LIMIT", side="BUY", quantity="0.05", limit_price="90000")
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "OPEN"
    assert body["type"] == "LIMIT"
    assert body["side"] == "BUY"
    assert body["symbol"] == "BTCUSDT"
    assert body["quantity"] == "0.05000000"
    assert body["limit_price"] == "90000.00000000"
    assert body["stop_price"] is None
    assert body["created_at"].endswith("Z")

    # Nakit bakiye değişmedi, trade/cash_entry yazılmadı, ama available_cash 4504.50 düştü
    assert await cash_of(uid) == "10000.00000000"
    assert await count_rows() == {"orders": 1, "trades": 0, "cash_entries": 1, "positions": 0}
    assert await avail_of(uid) == D("5495.50000000")  # 10000 - 0.05 * 90000 * 1.001

    # İkinci emir kalan available_cash'i aşarsa 422 INSUFFICIENT_FUNDS
    r2 = await post_order(client, type="LIMIT", side="BUY", quantity="0.07", limit_price="90000")
    assert r2.status_code == 422
    assert r2.json()["error"]["code"] == "INSUFFICIENT_FUNDS"


async def test_limit_and_stop_validation_errors(client, assets, market):
    """STOP + BUY ve eksik/fazla fiyat alanları 422 VALIDATION_ERROR döner."""
    await login(client)

    bad_payloads = [
        {"type": "STOP", "side": "BUY", "quantity": "0.01", "stop_price": "95000"},
        {"type": "LIMIT", "side": "BUY", "quantity": "0.01"},
        {"type": "LIMIT", "side": "BUY", "quantity": "0.01", "limit_price": "0"},
        {"type": "LIMIT", "side": "BUY", "quantity": "0.01",
         "limit_price": "90000", "stop_price": "89000"},
        {"type": "STOP", "side": "SELL", "quantity": "0.01"},
        {"type": "STOP", "side": "SELL", "quantity": "0.01", "stop_price": "0"},
        {"type": "STOP", "side": "SELL", "quantity": "0.01",
         "limit_price": "90000", "stop_price": "89000"},
        {"type": "MARKET", "side": "BUY", "quantity": "0.01", "limit_price": "90000"},
        {"type": "LIMIT", "side": "BUY", "quantity": "0.01", "limit_price": 90000},
    ]
    for payload in bad_payloads:
        order_limiter.reset()
        r = await post_order(client, **payload)
        assert r.status_code == 422, payload
        assert r.json()["error"]["code"] == "VALIDATION_ERROR", payload


async def test_limit_stop_filter_violations_and_open_sell_reservation(client, assets, market):
    await login(client)

    # min_notional limit_price ile hesaplanır: 0.00004 * 90000 = 3.6 < 5
    r_min = await post_order(client, type="LIMIT", side="BUY",
                             quantity="0.00004", limit_price="90000")
    assert r_min.status_code == 422
    assert r_min.json()["error"]["code"] == "FILTER_VIOLATION"

    # Önce 0.05 BTC al
    assert (await post_order(client, side="BUY", quantity="0.05")).status_code == 201

    # 0.03 BTC LIMIT SELL + 0.02 BTC STOP SELL → toplam 0.05 BTC (kabul)
    r_lim = await post_order(client, type="LIMIT", side="SELL",
                             quantity="0.03", limit_price="110000")
    assert r_lim.status_code == 201
    r_stp = await post_order(client, type="STOP", side="SELL",
                             quantity="0.02", stop_price="95000")
    assert r_stp.status_code == 201

    # Artık açık satışlara ayrılmamış coin kalmadı → 0.001 SELL reddedilir
    r_extra = await post_order(client, type="STOP", side="SELL",
                               quantity="0.001", stop_price="94000")
    assert r_extra.status_code == 422
    assert r_extra.json()["error"]["code"] == "INSUFFICIENT_POSITION"


async def test_too_many_open_orders_limit_is_20(client, assets, market):
    await login(client)
    created_ids: list[str] = []
    for _ in range(20):
        order_limiter.reset()
        r = await post_order(client, type="LIMIT", side="BUY",
                             quantity="0.001", limit_price="50000")
        assert r.status_code == 201
        created_ids.append(r.json()["order_id"])

    order_limiter.reset()
    r21 = await post_order(client, type="LIMIT", side="BUY",
                           quantity="0.001", limit_price="50000")
    assert r21.status_code == 422
    assert r21.json()["error"]["code"] == "TOO_MANY_OPEN_ORDERS"

    # Bir emir iptal edilince yenisi açılabilir
    assert (await client.delete(f"/orders/{created_ids[0]}")).status_code == 200
    order_limiter.reset()
    r_after = await post_order(client, type="LIMIT", side="BUY",
                               quantity="0.001", limit_price="50000")
    assert r_after.status_code == 201


async def test_limit_order_idempotency(client, assets, market):
    await login(client)
    key = uuid.uuid4()
    a = await post_order(client, key=key, type="LIMIT", side="BUY",
                         quantity="0.01", limit_price="90000")
    b = await post_order(client, key=key, type="LIMIT", side="BUY",
                         quantity="0.010", limit_price="90000.00")
    assert (a.status_code, b.status_code) == (201, 201)
    assert a.json() == b.json()
    assert (await count_rows())["orders"] == 1

    c = await post_order(client, key=key, type="LIMIT", side="BUY",
                         quantity="0.01", limit_price="91000")
    assert c.status_code == 422
    assert c.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


# --- GET /orders ve DELETE /orders/{order_id} ------------------------------------------------

async def test_list_orders_and_cancel_own_vs_other_user(client, assets, market):
    ayse_id = await login(client, "ayse@example.com")
    r_open = await post_order(client, type="LIMIT", side="BUY",
                              quantity="0.02", limit_price="90000")
    order_id = r_open.json()["order_id"]

    # GET /orders varsayılan OPEN
    listed = await client.get("/orders")
    assert listed.status_code == 200
    items = listed.json()
    assert len(items) == 1
    assert items[0]["order_id"] == order_id
    assert items[0]["status"] == "OPEN"
    assert items[0]["trade_id"] is None
    assert items[0]["reject_reason"] is None

    # Başka kullanıcı Ayşe'nin emrini göremez ve iptal edemez (404)
    await client.post("/auth/logout")
    await login(client, "mehmet@example.com")
    assert (await client.get("/orders")).json() == []
    r_other = await client.delete(f"/orders/{order_id}")
    assert r_other.status_code == 404
    assert r_other.json()["error"]["code"] == "ORDER_NOT_FOUND"

    # Olmayan emir de aynı 404
    r_missing = await client.delete(f"/orders/{uuid.uuid4()}")
    assert r_missing.status_code == 404
    assert r_missing.json()["error"]["code"] == "ORDER_NOT_FOUND"

    # Ayşe kendi emrini iptal eder → CANCELLED, available_cash geri açılır, bildirim gider
    await client.post("/auth/logout")
    await client.post("/auth/login", json={"email": "ayse@example.com", "password": PASSWORD})
    with subscribe_portfolio(ayse_id) as ev:
        r_del = await client.delete(f"/orders/{order_id}")
        assert r_del.status_code == 200
        assert r_del.json()["status"] == "CANCELLED"
        assert ev is not None and ev.is_set()

    assert await avail_of(ayse_id) == D("10000.00000000")
    assert (await client.get("/orders")).json() == []
    cancelled = (await client.get("/orders", params={"status": "CANCELLED"})).json()
    assert [o["order_id"] for o in cancelled] == [order_id]

    # İkinci kez iptal → 409 ORDER_NOT_OPEN
    r_again = await client.delete(f"/orders/{order_id}")
    assert r_again.status_code == 409
    assert r_again.json()["error"]["code"] == "ORDER_NOT_OPEN"


# --- fill_open_order: LIMIT BUY, LIMIT SELL, STOP SELL, bayat fiyat, REJECTED ----------------

async def test_fill_open_order_limit_buy_matches_guide_formula(user_id, quotes):
    """fill_open_order taze fiyatla → FILLED, rehberdeki formülle birebir aynı tutarlar."""
    created = await run_order(
        user_id,
        OrderRequest(uuid.uuid4(), "BTCUSDT", "BUY", D("0.05"),
                     order_type="LIMIT", limit_price=D("90000")),
        quotes,
    )
    order_id = uuid.UUID(created["order_id"])

    # Fiyat henüz düşmedi (ask 100010 > 90000) → tetiklenmez, OPEN kalır
    assert await run_fill(order_id, quotes) is None

    # Fiyat düştü ama bayat → yine tetiklenmez
    quotes.set("BTCUSDT", bid="89900", ask="89950")
    quotes.stale("BTCUSDT")
    assert await run_fill(order_id, quotes) is None

    # Fiyat taze ve ask <= limit_price → o anki ask (89950) üzerinden gerçekleşir
    quotes.set("BTCUSDT", bid="89900", ask="89950")
    with subscribe_portfolio(user_id) as ev:
        filled = await run_fill(order_id, quotes)
        assert ev is not None and ev.is_set()

    assert filled is not None
    assert filled["status"] == "FILLED"
    assert filled["trade_id"] is not None
    assert filled["reject_reason"] is None

    # 0.05 * 89950 = 4497.50, fee = 4.4975, toplam düşen = 4501.9975 → kalan 5498.0025
    assert await cash_of(user_id) == "5498.00250000"
    assert await count_rows() == {"orders": 1, "trades": 1, "cash_entries": 2, "positions": 1}

    # İkinci çağrı etkisiz
    assert await run_fill(order_id, quotes) is None


async def test_fill_open_order_limit_sell_and_stop_sell(user_id, quotes):
    """LIMIT SELL (bid >= limit_price) ve STOP SELL (bid <= stop_price) o anki bid ile dolar."""
    await run_order(user_id, OrderRequest(uuid.uuid4(), "BTCUSDT", "BUY", D("0.05")), quotes)
    # 0.05 BTC @ ask 100010, maliyet 5005.5005

    lim = await run_order(
        user_id,
        OrderRequest(uuid.uuid4(), "BTCUSDT", "SELL", D("0.02"),
                     order_type="LIMIT", limit_price=D("105000")),
        quotes,
    )
    stp = await run_order(
        user_id,
        OrderRequest(uuid.uuid4(), "BTCUSDT", "SELL", D("0.03"),
                     order_type="STOP", stop_price=D("95000")),
        quotes,
    )
    lim_id, stp_id = uuid.UUID(lim["order_id"]), uuid.UUID(stp["order_id"])

    # Fiyat 105000'e çıktı → LIMIT SELL dolar, STOP SELL dolmaz
    quotes.set("BTCUSDT", bid="105000", ask="105010")
    assert (await run_fill(lim_id, quotes))["status"] == "FILLED"
    assert await run_fill(stp_id, quotes) is None

    # Fiyat 94000'e düştü → STOP SELL 94000'den dolar
    quotes.set("BTCUSDT", bid="94000", ask="94010")
    res = await run_fill(stp_id, quotes)
    assert res is not None and res["status"] == "FILLED"

    async with engine.connect() as conn:
        assert await reconcile(conn) == []


async def test_fill_open_order_insufficient_position_marks_rejected(user_id, quotes):
    """Gerçekleşme anında elde coin kalmadıysa REJECTED + INSUFFICIENT_POSITION."""
    await run_order(user_id, OrderRequest(uuid.uuid4(), "BTCUSDT", "BUY", D("0.05")), quotes)
    created = await run_order(
        user_id,
        OrderRequest(uuid.uuid4(), "BTCUSDT", "SELL", D("0.05"),
                     order_type="STOP", stop_price=D("95000")),
        quotes,
    )
    order_id = uuid.UUID(created["order_id"])

    # Gerçekleşme anında elde coin kalmamış olsun. Piyasa satışı artık açık satış emrinin
    # rezerve ettiği miktarı satamadığı için (#158), pozisyon doğrudan silinerek simüle edilir.
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM positions WHERE symbol = 'BTCUSDT'"))
    trades_before = (await count_rows())["trades"]

    quotes.set("BTCUSDT", bid="94000", ask="94010")
    rejected = await run_fill(order_id, quotes)
    assert rejected is not None
    assert rejected["status"] == "REJECTED"
    assert rejected["reject_reason"] == "INSUFFICIENT_POSITION"
    assert (await count_rows())["trades"] == trades_before


# --- İptal-gerçekleşme yarışı ----------------------------------------------------------------

@pytest.mark.parametrize("run_no", range(10))
async def test_cancel_and_fill_race_is_mutually_exclusive(user_id, quotes, run_no):
    """İptal ve gerçekleşme aynı anda çalışır: emir ya CANCELLED ya FILLED olur, asla ikisi."""
    created = await run_order(
        user_id,
        OrderRequest(uuid.uuid4(), "BTCUSDT", "BUY", D("0.02"),
                     order_type="LIMIT", limit_price=D("90000")),
        quotes,
    )
    order_id = uuid.UUID(created["order_id"])
    quotes.set("BTCUSDT", bid="89990", ask="90000")

    async def do_cancel() -> str:
        try:
            res = await run_cancel(user_id, order_id)
            return res["status"]
        except AppError as exc:
            return exc.code

    async def do_fill() -> str:
        res = await run_fill(order_id, quotes)
        return res["status"] if res is not None else "NOOP"

    cancel_res, fill_res = await asyncio.gather(do_cancel(), do_fill())

    async with engine.connect() as conn:
        status_db = (await conn.execute(
            text("SELECT status FROM orders WHERE id = :id"), {"id": order_id}
        )).scalar_one()
        trade_count = (await conn.execute(
            text("SELECT count(*) FROM trades WHERE order_id = :id"), {"id": order_id}
        )).scalar_one()
        recon_issues = await reconcile(conn)

    if status_db == "CANCELLED":
        assert (cancel_res, fill_res) == ("CANCELLED", "NOOP")
        assert trade_count == 0
    else:
        assert status_db == "FILLED"
        assert (cancel_res, fill_res) == ("ORDER_NOT_OPEN", "FILLED")
        assert trade_count == 1
    assert recon_issues == []


# --- Mutabakat: emir-işlem değişmezi ---------------------------------------------------------

async def test_reconcile_detects_order_trade_mismatch(user_id, quotes):
    """FILLED emirde trade yoksa ya da CANCELLED emirde trade varsa mutabakat yakalar."""
    await run_order(user_id, OrderRequest(uuid.uuid4(), "BTCUSDT", "BUY", D("0.01")), quotes)
    open_order = await run_order(
        user_id,
        OrderRequest(uuid.uuid4(), "BTCUSDT", "BUY", D("0.01"),
                     order_type="LIMIT", limit_price=D("90000")),
        quotes,
    )
    async with engine.connect() as conn:
        assert await reconcile(conn) == []

    # 1) OPEN emri elle FILLED yap (trade yok) → order_trade tutarsızlığı
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE orders SET status = 'FILLED' WHERE id = :id"),
            {"id": uuid.UUID(open_order["order_id"])},
        )
    async with engine.connect() as conn:
        found = await reconcile(conn)
    assert [(i.kind, i.expected, i.actual) for i in found] == [("order_trade", D("1"), D("0"))]

    # 2) Trade'i olan MARKET emri elle CANCELLED yap → order_trade tutarsızlığı
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE orders SET status = 'OPEN' WHERE id = :id"),
            {"id": uuid.UUID(open_order["order_id"])},
        )
        await conn.execute(
            text("UPDATE orders SET status = 'CANCELLED' WHERE order_type = 'MARKET'"),
        )
    async with engine.connect() as conn:
        found2 = await reconcile(conn)
    assert [(i.kind, i.expected, i.actual) for i in found2] == [("order_trade", D("0"), D("1"))]



async def test_market_buy_cannot_spend_cash_reserved_by_open_limit_buy(client, assets, market):
    """Açık limit alımın ayırdığı para piyasa alımında harcanamaz (aynı para iki emirde olmaz)."""
    uid = await login(client)
    r = await post_order(client, type="LIMIT", side="BUY", quantity="0.10", limit_price="90000")
    assert r.status_code == 201
    assert await avail_of(uid) == D("991.00000000")  # 10000 - 0.10 * 90000 * 1.001

    # 0.05 BTC piyasa alımı ~5000 USDT ister; nakit 10000 ama kullanılabilir 991
    r2 = await post_order(client, side="BUY", quantity="0.05")
    assert r2.status_code == 422
    assert r2.json()["error"]["code"] == "INSUFFICIENT_FUNDS"
    assert await cash_of(uid) == "10000.00000000"


async def test_cancel_order_notifies_order_updated_only_to_owner(client, assets, market):
    """İptal edilen emrin order_updated (CANCELLED) olayı yalnızca sahibinin kuyruğuna düşer."""
    mehmet_id = await login(client, "mehmet@example.com")
    await client.post("/auth/logout")
    ayse_id = await login(client, "ayse@example.com")

    r_open = await post_order(client, type="LIMIT", side="BUY",
                              quantity="0.02", limit_price="90000")
    assert r_open.status_code == 201
    order_id = r_open.json()["order_id"]

    with (
        subscribe_user_events(ayse_id) as sub_owner,
        subscribe_user_events(mehmet_id) as sub_other,
    ):
        r_del = await client.delete(f"/orders/{order_id}")
        assert r_del.status_code == 200
        body = r_del.json()
        assert body["status"] == "CANCELLED"

        assert sub_owner is not None and sub_other is not None
        assert sub_owner.wakeup.is_set()
        assert sub_owner.portfolio_dirty is True
        events = sub_owner.drain_events()
        assert events == [("order_updated", body)]
        assert events[0][1]["order_id"] == order_id
        assert events[0][1]["status"] == "CANCELLED"

        assert not sub_other.wakeup.is_set()
        assert sub_other.portfolio_dirty is False
        assert sub_other.drain_events() == []


async def test_market_sell_blocked_by_open_limit_sell_reservation(client, assets, market):
    await login(client)
    assert (await post_order(client, side="BUY", quantity="0.01")).status_code == 201
    r_lim = await post_order(
        client, type="LIMIT", side="SELL", quantity="0.01", limit_price="110000"
    )
    assert r_lim.status_code == 201
    lim_id = r_lim.json()["order_id"]

    pf_before = (await client.get("/portfolio")).json()

    r_mkt = await post_order(client, side="SELL", quantity="0.01")
    assert r_mkt.status_code == 422
    assert r_mkt.json()["error"]["code"] == "INSUFFICIENT_POSITION"

    pf_after = (await client.get("/portfolio")).json()
    assert pf_after["cash"] == pf_before["cash"]
    assert pf_after["positions"] == pf_before["positions"]

    r_orders = await client.get("/orders")
    assert r_orders.status_code == 200
    open_order = next(o for o in r_orders.json() if o["order_id"] == lim_id)
    assert open_order["status"] == "OPEN"


async def test_market_sell_allows_only_unreserved_quantity(client, assets, market):
    await login(client)
    assert (await post_order(client, side="BUY", quantity="0.01")).status_code == 201
    assert (
        await post_order(
            client, type="LIMIT", side="SELL", quantity="0.004", limit_price="110000"
        )
    ).status_code == 201

    r_excess = await post_order(client, side="SELL", quantity="0.007")
    assert r_excess.status_code == 422
    assert r_excess.json()["error"]["code"] == "INSUFFICIENT_POSITION"

    r_ok = await post_order(client, side="SELL", quantity="0.006")
    assert r_ok.status_code == 201


async def test_market_sell_succeeds_after_open_limit_sell_cancelled(client, assets, market):
    await login(client)
    assert (await post_order(client, side="BUY", quantity="0.01")).status_code == 201
    r_lim = await post_order(
        client, type="LIMIT", side="SELL", quantity="0.01", limit_price="110000"
    )
    assert r_lim.status_code == 201
    order_id = r_lim.json()["order_id"]

    r_blocked = await post_order(client, side="SELL", quantity="0.01")
    assert r_blocked.status_code == 422
    assert r_blocked.json()["error"]["code"] == "INSUFFICIENT_POSITION"

    r_cancel = await client.delete(f"/orders/{order_id}")
    assert r_cancel.status_code == 200

    r_sell = await post_order(client, side="SELL", quantity="0.01")
    assert r_sell.status_code == 201


# --- Geçici vs kalıcı açık emir hataları (#174) ----------------------------------------------

def test_open_order_fill_error_policy_table():
    """Geçici piyasa hataları RETRY, kalıcı hesap/kural hataları REJECT olarak tanımlı olmalı."""
    assert OPEN_ORDER_FILL_ERROR_POLICY["DEPTH_EXCEEDED"] == "RETRY"
    assert OPEN_ORDER_FILL_ERROR_POLICY["QUOTE_STALE"] == "RETRY"
    assert OPEN_ORDER_FILL_ERROR_POLICY["PRICE_MOVED"] == "RETRY"
    assert OPEN_ORDER_FILL_ERROR_POLICY["INSUFFICIENT_FUNDS"] == "REJECT"
    assert OPEN_ORDER_FILL_ERROR_POLICY["INSUFFICIENT_POSITION"] == "REJECT"
    assert OPEN_ORDER_FILL_ERROR_POLICY["FILTER_VIOLATION"] == "REJECT"


async def test_fill_open_order_depth_exceeded_keeps_open_then_fills_when_depth_recovers(
    user_id, quotes, caplog
):
    """DEPTH_EXCEEDED geçici hatadır: emir OPEN kalır, derinlik düzelince FILLED olur."""
    caplog.set_level(logging.INFO, logger="app.orders.decision")
    created = await run_order(
        user_id,
        OrderRequest(uuid.uuid4(), "BTCUSDT", "BUY", D("0.05"),
                     order_type="LIMIT", limit_price=D("90000")),
        quotes,
    )
    order_id = uuid.UUID(created["order_id"])

    # Tetik koşulu tutuyor (ask <= 90000) ama derinlik 0.02 < 0.05
    quotes.set("BTCUSDT", bid="89900", ask="89950", qty="0.02")
    with subscribe_portfolio(user_id) as ev:
        deferred = await run_fill(order_id, quotes)
        assert deferred is None
        assert ev is not None and not ev.is_set()

    async with engine.connect() as conn:
        row = (await conn.execute(
            text("SELECT status, reject_reason FROM orders WHERE id = :id"),
            {"id": order_id},
        )).one()
        assert row == ("OPEN", None)
    assert await count_rows() == {"orders": 1, "trades": 0, "cash_entries": 1, "positions": 0}
    assert await cash_of(user_id) == "10000.00000000"
    assert await avail_of(user_id) == D("5495.50000000")
    assert any(
        "result=DEFERRED:DEPTH_EXCEEDED" in rec.getMessage()
        for rec in caplog.records
        if rec.name == "app.orders.decision"
    )

    # Sonraki tikte derinlik yeterli olunca aynı emir FILLED olur
    quotes.set("BTCUSDT", bid="89900", ask="89950", qty="0.10")
    with subscribe_portfolio(user_id) as ev:
        filled = await run_fill(order_id, quotes)
        assert ev is not None and ev.is_set()

    assert filled is not None
    assert filled["status"] == "FILLED"
    assert filled["trade_id"] is not None
    assert filled["reject_reason"] is None

    async with engine.connect() as conn:
        assert await reconcile(conn) == []


async def test_fill_open_order_insufficient_funds_marks_rejected(user_id, quotes):
    """Gerçekleşme anında bakiye yetmezse kalıcı REJECTED + INSUFFICIENT_FUNDS."""
    created = await run_order(
        user_id,
        OrderRequest(uuid.uuid4(), "BTCUSDT", "BUY", D("0.05"),
                     order_type="LIMIT", limit_price=D("90000")),
        quotes,
    )
    order_id = uuid.UUID(created["order_id"])

    # Gerçekleşme anında bakiyenin yetersiz kaldığı durumu simüle et
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE accounts SET cash = 100 WHERE user_id = :uid"),
            {"uid": user_id},
        )
    trades_before = (await count_rows())["trades"]

    quotes.set("BTCUSDT", bid="89900", ask="89950", qty="10")
    rejected = await run_fill(order_id, quotes)
    assert rejected is not None
    assert rejected["status"] == "REJECTED"
    assert rejected["reject_reason"] == "INSUFFICIENT_FUNDS"
    assert (await count_rows())["trades"] == trades_before
