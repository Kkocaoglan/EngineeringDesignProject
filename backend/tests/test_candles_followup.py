"""Mum geçmişi devam testleri (K3 · Issue #72):
1. BinanceKlineStream kopup yeniden bağlanınca arada kaçan dakikalar REST klines ile doldurulur.
2. MARKET_SOURCE=replay ve random modlarında akan fiyatlardan 1m mum üretilir ve
   GET /markets/{symbol}/candles boş olmayan mum listesi döner.
"""

import asyncio
import json
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from app.config import Settings
from app.main import app
from app.market.candles import BinanceKlineStream, CandleStore, get_candle_store
from app.market.provider import get_quote_store
from app.market.random_walk import RandomWalkProvider
from app.market.replay import ReplayProvider
from app.orders.quotes import Quote
from tests.fake_clock import FakeClock

BASE_TIME = datetime(2026, 10, 18, 12, 0, 0, tzinfo=UTC)
BASE_MS = int(BASE_TIME.timestamp()) * 1000


def _rest_row(minute_offset: int, price: str) -> list:
    open_ms = BASE_MS + minute_offset * 60_000
    return [
        open_ms, price, price, price, price, "1.0", open_ms + 59_999, "100", 1, "0.5", "50", "0"
    ]


def _ws_kline(minute_offset: int, price: str, symbol: str = "BTCUSDT") -> str:
    open_ms = BASE_MS + minute_offset * 60_000
    return json.dumps(
        {
            "stream": f"{symbol.lower()}@kline_1m",
            "data": {
                "e": "kline",
                "E": open_ms + 1_000,
                "s": symbol,
                "k": {
                    "t": open_ms,
                    "T": open_ms + 59_999,
                    "s": symbol,
                    "i": "1m",
                    "o": price,
                    "c": price,
                    "h": price,
                    "l": price,
                    "v": "1.0",
                    "x": False,
                },
            },
        }
    )


@pytest.mark.asyncio
async def test_kline_stream_backfills_missed_minutes_on_reconnect():
    """Kopma sonrası yeniden bağlanmada REST klines (MockTransport) çağrılır ve kaçan
    1., 2. ve 3. dakikalar doldurularak grafikte boşluk kalmaz."""
    rest_calls = 0
    ws_connections = 0
    done = asyncio.Event()

    def rest_handler(request: httpx.Request) -> httpx.Response:
        nonlocal rest_calls
        rest_calls += 1
        assert request.url.path == "/api/v3/klines"
        # Kaçan 0..3 dakikalarını REST üzerinden geri döndür
        rows = [
            _rest_row(0, "100000"),
            _rest_row(1, "100100"),
            _rest_row(2, "100200"),
            _rest_row(3, "100300"),
        ]
        return httpx.Response(200, json=rows)

    async def fake_binance(connection):
        nonlocal ws_connections
        ws_connections += 1
        with suppress(ConnectionClosed):
            if ws_connections == 1:
                await connection.send(_ws_kline(0, "100000"))
                return  # Kopuş! (1, 2, 3. dakikalar WS'ten kaçıyor)
            # 2. bağlantı: canlı 4. dakika gelir
            await connection.send(_ws_kline(4, "100400"))
            await done.wait()

    store = CandleStore()
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(rest_handler)) as http_client,
        serve(fake_binance, "127.0.0.1", 0) as server,
    ):
        port = server.sockets[0].getsockname()[1]
        stream = BinanceKlineStream(
            symbols=["BTCUSDT"],
            ws_url=f"ws://127.0.0.1:{port}",
            store=store,
            http_client=http_client,
        )
        task = asyncio.create_task(stream.run_forever(base_delay=0.05, max_delay=0.1))
        try:
            for _ in range(100):
                if len(store.get_candles("BTCUSDT", limit=10)) >= 5:
                    break
                await asyncio.sleep(0.02)
            candles = store.get_candles("BTCUSDT", limit=10)
            assert ws_connections >= 2
            assert rest_calls >= 1
            assert [c.open_time for c in candles] == [
                BASE_TIME + timedelta(minutes=i) for i in range(5)
            ]
            assert [c.close for c in candles] == [
                Decimal("100000"),
                Decimal("100100"),
                Decimal("100200"),
                Decimal("100300"),
                Decimal("100400"),
            ]
        finally:
            done.set()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task


def test_candle_store_update_from_quote_aggregates_ohlc_per_minute():
    store = CandleStore()
    ticks = [
        (BASE_TIME + timedelta(seconds=5), Decimal("100")),
        (BASE_TIME + timedelta(seconds=20), Decimal("105")),
        (BASE_TIME + timedelta(seconds=35), Decimal("97")),
        (BASE_TIME + timedelta(seconds=55), Decimal("102")),
        (BASE_TIME + timedelta(minutes=1, seconds=10), Decimal("103")),
    ]
    for ts, bid in ticks:
        store.update_from_quote(
            Quote("BTCUSDT", bid, bid + Decimal("1"), Decimal("5"), Decimal("5"), ts)
        )

    candles = store.get_candles("BTCUSDT", limit=10)
    assert len(candles) == 2
    c0, c1 = candles
    assert c0.open_time == BASE_TIME
    assert (c0.open, c0.high, c0.low, c0.close) == (
        Decimal("100"),
        Decimal("105"),
        Decimal("97"),
        Decimal("102"),
    )
    assert c1.open_time == BASE_TIME + timedelta(minutes=1)
    assert (c1.open, c1.high, c1.low, c1.close) == (
        Decimal("103"),
        Decimal("103"),
        Decimal("103"),
        Decimal("103"),
    )


@pytest.mark.asyncio
async def test_replay_mode_populates_candles_endpoint(monkeypatch):
    """MARKET_SOURCE=replay iken GET /markets/{symbol}/candles boş olmayan mum listesi döner."""
    replay_settings = Settings(
        database_url="postgresql+asyncpg://app:x@localhost:5432/none",
        secret_key="test-secret-key-at-least-32-characters-long",
        market_source="replay",
    )
    monkeypatch.setattr("app.config.get_settings", lambda: replay_settings)

    quote_store = get_quote_store()
    candle_store = get_candle_store()
    quote_store.clear()
    candle_store.clear()
    try:
        provider = ReplayProvider(
            symbols=["BTCUSDT", "ETHUSDT"],
            clock=FakeClock(BASE_TIME),
            store=quote_store,
        )
        assert provider.load_snapshot() == 2

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/markets/BTCUSDT/candles?limit=300")
        assert resp.status_code == 200
        rows = resp.json()
        assert len(rows) >= 1
        first = rows[0]
        assert Decimal(first["low"]) <= Decimal(first["open"]) <= Decimal(first["high"])
        assert Decimal(first["low"]) <= Decimal(first["close"]) <= Decimal(first["high"])
    finally:
        quote_store.clear()
        candle_store.clear()


@pytest.mark.asyncio
async def test_random_mode_populates_candles_endpoint(monkeypatch):
    """MARKET_SOURCE=random iken akan rastgele adımlar da 1m mumları besler."""
    random_settings = Settings(
        database_url="postgresql+asyncpg://app:x@localhost:5432/none",
        secret_key="test-secret-key-at-least-32-characters-long",
        market_source="random",
    )
    monkeypatch.setattr("app.config.get_settings", lambda: random_settings)

    quote_store = get_quote_store()
    candle_store = get_candle_store()
    quote_store.clear()
    candle_store.clear()
    clock = FakeClock(BASE_TIME)
    try:
        provider = RandomWalkProvider(
            symbols=["ETHUSDT"],
            clock=clock,
            store=quote_store,
            seed=42,
        )
        provider.load_snapshot()
        clock.advance(60)
        provider.step()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/markets/ETHUSDT/candles?limit=300")
        assert resp.status_code == 200
        rows = resp.json()
        assert len(rows) == 2
    finally:
        quote_store.clear()
        candle_store.clear()
