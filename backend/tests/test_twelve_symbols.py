"""12 sembol tam entegrasyon testleri (K3 · Issue #156).

Tamamı internetsizdir (canlı Binance bağlantısı yok):
- Varsayılan SYMBOLS listesi 12 sembolü içerir.
- GET /markets ve GET /ready 12/12 sembolü kurallarıyla işleme açık gösterir.
- 7 yeni sembolün her biri için FILTER_VIOLATION, MARKET BUY/SELL, LIMIT BUY/SELL,
  STOP SELL, fiyat alarmı ve ardından app.reconcile 0 tutarsızlık doğrulanır.
- MARKET_SOURCE=replay ve random modları 12 sembolde fiyat ve 1m mum üretir.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings, get_settings
from app.db import SessionLocal, engine
from app.main import app, get_ready_clock
from app.market.candles import CandleStore
from app.market.clock import FakeClock
from app.market.exchange_info import sync_assets
from app.market.provider import QuoteStore, get_quote_store
from app.market.random_walk import (
    DEFAULT_INITIAL_BIDS,
    DEFAULT_TICK_SIZES,
    RandomWalkProvider,
)
from app.market.replay import ReplayProvider
from app.market.router import get_clock
from app.orders.quotes import get_quote_source
from app.ratelimit import order_limiter
from app.reconcile import reconcile
from app.triggers.engine import process_triggers_once
from tests.fakes import FakeQuoteSource

NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
PASSWORD = "guclu-sifre-123"
EXCHANGE_INFO_SAMPLE = json.loads(
    (Path(__file__).parent / "fixtures" / "exchange_info_sample.json").read_text(encoding="utf-8")
)

ALL_12_SYMBOLS = [
    "BTCUSDT",
    "ETHUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "SOLUSDT",
    "DOGEUSDT",
    "TRXUSDT",
    "ADAUSDT",
    "LINKUSDT",
    "LTCUSDT",
    "AVAXUSDT",
    "NEARUSDT",
]

NEW_7_CASES = [
    {
        "symbol": "DOGEUSDT",
        "step": Decimal("1"),
        "bid": "0.15000",
        "ask": "0.15100",
        "bad_qty": "2",
        "buy_qty": "100.7",
        "expected_buy_qty": Decimal("100"),
        "sell_qty": "20",
        "limit_buy_qty": "30",
        "limit_buy_price": "0.14000",
        "limit_sell_qty": "20",
        "limit_sell_price": "0.18000",
        "stop_sell_qty": "20",
        "stop_sell_price": "0.12000",
        "alert_price": "0.19000",
    },
    {
        "symbol": "TRXUSDT",
        "step": Decimal("0.1"),
        "bid": "0.2800",
        "ask": "0.2810",
        "bad_qty": "5",
        "buy_qty": "100.07",
        "expected_buy_qty": Decimal("100.0"),
        "sell_qty": "25.0",
        "limit_buy_qty": "30.0",
        "limit_buy_price": "0.2600",
        "limit_sell_qty": "25.0",
        "limit_sell_price": "0.3200",
        "stop_sell_qty": "25.0",
        "stop_sell_price": "0.2400",
        "alert_price": "0.3300",
    },
    {
        "symbol": "ADAUSDT",
        "step": Decimal("0.1"),
        "bid": "0.3500",
        "ask": "0.3510",
        "bad_qty": "5",
        "buy_qty": "100.07",
        "expected_buy_qty": Decimal("100.0"),
        "sell_qty": "25.0",
        "limit_buy_qty": "30.0",
        "limit_buy_price": "0.3200",
        "limit_sell_qty": "25.0",
        "limit_sell_price": "0.4000",
        "stop_sell_qty": "25.0",
        "stop_sell_price": "0.3000",
        "alert_price": "0.4100",
    },
    {
        "symbol": "LINKUSDT",
        "step": Decimal("0.01"),
        "bid": "12.000",
        "ask": "12.020",
        "bad_qty": "0.10",
        "buy_qty": "5.007",
        "expected_buy_qty": Decimal("5.00"),
        "sell_qty": "1.00",
        "limit_buy_qty": "1.00",
        "limit_buy_price": "11.500",
        "limit_sell_qty": "1.00",
        "limit_sell_price": "13.000",
        "stop_sell_qty": "1.00",
        "stop_sell_price": "11.000",
        "alert_price": "13.500",
    },
    {
        "symbol": "LTCUSDT",
        "step": Decimal("0.001"),
        "bid": "70.00",
        "ask": "70.10",
        "bad_qty": "0.010",
        "buy_qty": "1.0007",
        "expected_buy_qty": Decimal("1.000"),
        "sell_qty": "0.200",
        "limit_buy_qty": "0.200",
        "limit_buy_price": "68.00",
        "limit_sell_qty": "0.200",
        "limit_sell_price": "75.00",
        "stop_sell_qty": "0.200",
        "stop_sell_price": "65.00",
        "alert_price": "76.00",
    },
    {
        "symbol": "AVAXUSDT",
        "step": Decimal("0.01"),
        "bid": "20.000",
        "ask": "20.050",
        "bad_qty": "0.10",
        "buy_qty": "3.007",
        "expected_buy_qty": Decimal("3.00"),
        "sell_qty": "0.50",
        "limit_buy_qty": "0.50",
        "limit_buy_price": "19.000",
        "limit_sell_qty": "0.50",
        "limit_sell_price": "22.000",
        "stop_sell_qty": "0.50",
        "stop_sell_price": "18.000",
        "alert_price": "22.500",
    },
    {
        "symbol": "NEARUSDT",
        "step": Decimal("0.1"),
        "bid": "3.500",
        "ask": "3.510",
        "bad_qty": "0.5",
        "buy_qty": "20.07",
        "expected_buy_qty": Decimal("20.0"),
        "sell_qty": "4.0",
        "limit_buy_qty": "4.0",
        "limit_buy_price": "3.200",
        "limit_sell_qty": "4.0",
        "limit_sell_price": "4.000",
        "stop_sell_qty": "4.0",
        "stop_sell_price": "3.000",
        "alert_price": "4.100",
    },
]


async def _sync_all_12_assets() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v3/exchangeInfo"
        return httpx.Response(200, json=EXCHANGE_INFO_SAMPLE)

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as http_client:
        written = await sync_assets(ALL_12_SYMBOLS, client=http_client)
    assert written == 12


async def _post_order(client: AsyncClient, payload: dict) -> httpx.Response:
    order_limiter.reset()
    return await client.post(
        "/orders",
        headers={"Idempotency-Key": str(uuid.uuid4())},
        json=payload,
    )


def test_default_settings_and_random_walk_maps_cover_all_12_symbols():
    default_settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://app:x@127.0.0.1:5432/none",
        secret_key="test-secret-key-at-least-32-characters-long",
    )
    assert default_settings.symbol_list == ALL_12_SYMBOLS
    assert get_settings().symbol_list == ALL_12_SYMBOLS
    for sym in ALL_12_SYMBOLS:
        assert sym in DEFAULT_INITIAL_BIDS
        assert sym in DEFAULT_TICK_SIZES
        assert DEFAULT_INITIAL_BIDS[sym] > Decimal("0")
        assert DEFAULT_TICK_SIZES[sym] > Decimal("0")


@pytest.mark.asyncio
async def test_get_markets_and_ready_show_12_of_12_tradeable_from_replay():
    await _sync_all_12_assets()
    store = QuoteStore()
    clock = FakeClock(NOW)
    provider = ReplayProvider(symbols=ALL_12_SYMBOLS, clock=clock, store=store)
    assert provider.load_snapshot() == 12

    app.dependency_overrides[get_quote_store] = lambda: store
    app.dependency_overrides[get_clock] = lambda: clock
    app.dependency_overrides[get_ready_clock] = lambda: clock
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_markets = await client.get("/markets")
            r_ready = await client.get("/ready")

        assert r_markets.status_code == 200
        items = r_markets.json()
        assert len(items) == 12
        assert [item["symbol"] for item in items] == ALL_12_SYMBOLS
        for item in items:
            assert item["tradeable"] is True
            assert item["bid"] is not None
            assert item["ask"] is not None
            assert item["step_size"] is not None
            assert item["min_qty"] is not None
            assert item["min_notional"] is not None
            assert item["fee_rate"] == "0.00100000"

        assert r_ready.status_code == 200
        assert r_ready.json() == {"db": "ok", "market": "HEALTHY", "symbols_open": 12}
    finally:
        app.dependency_overrides.pop(get_quote_store, None)
        app.dependency_overrides.pop(get_clock, None)
        app.dependency_overrides.pop(get_ready_clock, None)


def test_replay_and_random_modes_populate_quotes_and_candles_for_all_12_symbols():
    # 1) Replay modu
    replay_store = QuoteStore()
    replay_candles = CandleStore()
    replay_store.set_on_update(replay_candles.update_from_quote)
    replay_clock = FakeClock(NOW)
    replay_provider = ReplayProvider(symbols=ALL_12_SYMBOLS, clock=replay_clock, store=replay_store)
    assert replay_provider.load_snapshot() == 12
    for sym in ALL_12_SYMBOLS:
        q = replay_store.get(sym)
        assert q is not None and Decimal("0") < q.bid <= q.ask
        assert len(replay_candles.get_candles(sym, limit=10)) >= 1

    # 2) Random modu
    random_store = QuoteStore()
    random_candles = CandleStore()
    random_store.set_on_update(random_candles.update_from_quote)
    random_clock = FakeClock(NOW)
    random_provider = RandomWalkProvider(
        symbols=ALL_12_SYMBOLS, clock=random_clock, store=random_store, seed=42
    )
    assert random_provider.load_snapshot() == 12
    random_clock.advance(60)
    stepped = random_provider.step()
    assert len(stepped) == 12
    for sym in ALL_12_SYMBOLS:
        q = random_store.get(sym)
        assert q is not None and Decimal("0") < q.bid < q.ask
        assert len(random_candles.get_candles(sym, limit=10)) == 2


@pytest.mark.asyncio
async def test_all_seven_new_symbols_orders_triggers_alerts_and_reconcile(client: AsyncClient):
    """Her yeni sembolde kural ihlali, market alım/satım, limit alım/satım, stop satış ve
    fiyat alarmı çalışır; tüm işlemler sonrası reconcile 0 tutarsızlık döner."""
    await _sync_all_12_assets()
    r_reg = await client.post(
        "/auth/register", json={"email": "twelve@example.com", "password": PASSWORD}
    )
    assert r_reg.status_code == 201
    r_log = await client.post(
        "/auth/login", json={"email": "twelve@example.com", "password": PASSWORD}
    )
    assert r_log.status_code == 200

    quotes = FakeQuoteSource()
    clock = FakeClock(NOW)
    app.dependency_overrides[get_quote_source] = lambda: quotes
    try:
        for case in NEW_7_CASES:
            sym = case["symbol"]
            quotes.set(sym, bid=case["bid"], ask=case["ask"], qty="1000")

            # 1) minNotional altı → 422 FILTER_VIOLATION
            r_bad = await _post_order(
                client, {"symbol": sym, "side": "BUY", "quantity": case["bad_qty"]}
            )
            assert r_bad.status_code == 422, f"{sym} minNotional reddedilmeliydi"
            assert r_bad.json()["error"]["code"] == "FILTER_VIOLATION"

            # 2) MARKET BUY (stepSize'a aşağı yuvarlanır)
            r_buy = await _post_order(
                client, {"symbol": sym, "side": "BUY", "quantity": case["buy_qty"]}
            )
            assert r_buy.status_code == 201, f"{sym} MARKET BUY başarısız: {r_buy.text}"
            filled_qty = Decimal(r_buy.json()["quantity"])
            assert filled_qty == case["expected_buy_qty"]
            assert filled_qty % case["step"] == 0

            # 3) MARKET SELL
            r_sell = await _post_order(
                client, {"symbol": sym, "side": "SELL", "quantity": case["sell_qty"]}
            )
            assert r_sell.status_code == 201, f"{sym} MARKET SELL başarısız: {r_sell.text}"

            # 4) LIMIT BUY → açılır ve ask <= limit_price olunca tetiklenir
            r_lb = await _post_order(
                client,
                {
                    "symbol": sym,
                    "side": "BUY",
                    "type": "LIMIT",
                    "quantity": case["limit_buy_qty"],
                    "limit_price": case["limit_buy_price"],
                },
            )
            assert r_lb.status_code == 201, f"{sym} LIMIT BUY başarısız: {r_lb.text}"
            lb_id = r_lb.json()["order_id"]

            lb_p = Decimal(case["limit_buy_price"])
            quotes.set(sym, bid=str(lb_p - Decimal("0.0001")), ask=str(lb_p), qty="1000")
            _, updated = await process_triggers_once(
                session_factory=SessionLocal,
                quotes=quotes,
                clock=clock,
                symbols=[sym],
                on_alert_triggered=lambda *_: None,
                on_order_updated=lambda *_: None,
            )
            assert updated == 1

            # 5) LIMIT SELL → açılır ve bid >= limit_price olunca tetiklenir
            quotes.set(sym, bid=case["bid"], ask=case["ask"], qty="1000")
            r_ls = await _post_order(
                client,
                {
                    "symbol": sym,
                    "side": "SELL",
                    "type": "LIMIT",
                    "quantity": case["limit_sell_qty"],
                    "limit_price": case["limit_sell_price"],
                },
            )
            assert r_ls.status_code == 201, f"{sym} LIMIT SELL başarısız: {r_ls.text}"
            ls_id = r_ls.json()["order_id"]

            ls_p = Decimal(case["limit_sell_price"])
            quotes.set(sym, bid=str(ls_p), ask=str(ls_p + Decimal("0.001")), qty="1000")
            _, updated = await process_triggers_once(
                session_factory=SessionLocal,
                quotes=quotes,
                clock=clock,
                symbols=[sym],
                on_alert_triggered=lambda *_: None,
                on_order_updated=lambda *_: None,
            )
            assert updated == 1

            # 6) STOP SELL → açılır ve bid <= stop_price olunca tetiklenir
            quotes.set(sym, bid=case["bid"], ask=case["ask"], qty="1000")
            r_ss = await _post_order(
                client,
                {
                    "symbol": sym,
                    "side": "SELL",
                    "type": "STOP",
                    "quantity": case["stop_sell_qty"],
                    "stop_price": case["stop_sell_price"],
                },
            )
            assert r_ss.status_code == 201, f"{sym} STOP SELL başarısız: {r_ss.text}"
            ss_id = r_ss.json()["order_id"]

            ss_p = Decimal(case["stop_sell_price"])
            quotes.set(sym, bid=str(ss_p), ask=str(ss_p + Decimal("0.001")), qty="1000")
            _, updated = await process_triggers_once(
                session_factory=SessionLocal,
                quotes=quotes,
                clock=clock,
                symbols=[sym],
                on_alert_triggered=lambda *_: None,
                on_order_updated=lambda *_: None,
            )
            assert updated == 1

            # Üç tetiklenen emir de FILLED listesinde olmalı
            r_filled = await client.get("/orders?status=FILLED")
            assert r_filled.status_code == 200
            filled_ids = {item["order_id"] for item in r_filled.json()}
            assert {lb_id, ls_id, ss_id}.issubset(filled_ids)

            # 7) Fiyat alarmı oluştur ve tetikle
            r_alert = await client.post(
                "/alerts",
                json={"symbol": sym, "direction": "ABOVE", "price": case["alert_price"]},
            )
            assert r_alert.status_code == 201, f"{sym} alarm oluşturma başarısız: {r_alert.text}"
            ap = Decimal(case["alert_price"])
            quotes.set(sym, bid=str(ap), ask=str(ap + Decimal("0.001")), qty="1000")
            fired_alerts, _ = await process_triggers_once(
                session_factory=SessionLocal,
                quotes=quotes,
                clock=clock,
                symbols=[sym],
                on_alert_triggered=lambda *_: None,
                on_order_updated=lambda *_: None,
            )
            assert fired_alerts == 1

        # Tüm 7 yeni sembolle yapılan 35 işlemden sonra mutabakat 0 tutarsızlık vermeli
        async with engine.connect() as conn:
            issues = await reconcile(conn)
        assert issues == []
    finally:
        app.dependency_overrides.pop(get_quote_source, None)
