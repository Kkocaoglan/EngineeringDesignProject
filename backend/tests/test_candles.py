"""Mum geçmişi ve kline akışı testleri (K3 · görev 3.10).

İnternetsiz: REST için httpx.MockTransport, WebSocket için yerel sahte Binance sunucusu kullanılır.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from websockets.asyncio.server import serve

from app.main import app
from app.market.candles import (
    BinanceKlineStream,
    Candle,
    CandleStore,
    get_candle_store,
    kline_stream_url,
    parse_kline_message,
    parse_rest_klines,
    sync_candles,
)
from app.market.clock import iso_utc

BASE_TIME = datetime(2026, 10, 15, 12, 0, 0, tzinfo=UTC)
BASE_MS = int(BASE_TIME.timestamp()) * 1000
SYMBOLS = ["BTCUSDT", "ETHUSDT"]


def make_rest_row(
    minute_offset: int = 0,
    o: str = "100000.00",
    h: str = "100050.00",
    lo: str = "99980.00",
    c: str = "100020.00",
) -> list:
    open_ms = BASE_MS + minute_offset * 60_000
    close_ms = open_ms + 59_999
    return [open_ms, o, h, lo, c, "12.345", close_ms, "1234500", 42, "6.0", "600000", "0"]


def make_ws_kline(
    symbol: str = "BTCUSDT",
    minute_offset: int = 0,
    o: str = "100000.00",
    h: str = "100050.00",
    lo: str = "99980.00",
    c: str = "100020.00",
    interval: str = "1m",
    is_closed: bool = False,
) -> str:
    open_ms = BASE_MS + minute_offset * 60_000
    return json.dumps(
        {
            "stream": f"{symbol.lower()}@kline_{interval}",
            "data": {
                "e": "kline",
                "E": open_ms + 5_000,
                "s": symbol,
                "k": {
                    "t": open_ms,
                    "T": open_ms + 59_999,
                    "s": symbol,
                    "i": interval,
                    "o": o,
                    "c": c,
                    "h": h,
                    "l": lo,
                    "v": "1.25",
                    "x": is_closed,
                },
            },
        }
    )


def test_kline_stream_url_combines_symbols():
    url = kline_stream_url("wss://data-stream.binance.vision/", SYMBOLS)
    assert url == (
        "wss://data-stream.binance.vision/stream?streams=btcusdt@kline_1m/ethusdt@kline_1m"
    )


def test_parse_rest_klines_valid_and_sorted():
    payload = [
        make_rest_row(minute_offset=2, o="102", h="105", lo="101", c="104"),
        make_rest_row(minute_offset=0, o="100", h="103", lo="99", c="101"),
        make_rest_row(minute_offset=1, o="101", h="104", lo="100", c="102"),
    ]
    candles = parse_rest_klines("btcusdt", payload)
    assert len(candles) == 3
    assert [c.open_time for c in candles] == [
        BASE_TIME,
        BASE_TIME + timedelta(minutes=1),
        BASE_TIME + timedelta(minutes=2),
    ]
    for c in candles:
        assert c.symbol == "BTCUSDT"
        assert isinstance(c.open, Decimal)
        assert isinstance(c.high, Decimal)
        assert isinstance(c.low, Decimal)
        assert isinstance(c.close, Decimal)


def test_parse_rest_klines_skips_invalid_rows():
    payload = [
        make_rest_row(0, o="100", h="105", lo="99", c="102"),
        [BASE_MS + 60_000, "100"],  # eksik sütun
        make_rest_row(2, o="0", h="105", lo="99", c="102"),  # sıfır fiyat
        make_rest_row(3, o="100", h="90", lo="95", c="92"),  # low > high
        make_rest_row(4, o="110", h="105", lo="99", c="102"),  # open > high
        make_rest_row(5, o="NaN", h="105", lo="99", c="102"),  # NaN
        make_rest_row(6, o="100", h="Infinity", lo="99", c="102"),
        ["bad-ts", "100", "105", "99", "102"],
    ]
    candles = parse_rest_klines("BTCUSDT", payload)
    assert len(candles) == 1
    assert candles[0].open_time == BASE_TIME
    assert parse_rest_klines("BTCUSDT", {"not": "a list"}) == []


def test_parse_kline_message_valid_and_bytes():
    candle = parse_kline_message(make_ws_kline().encode(), allowed=set(SYMBOLS))
    assert candle == Candle(
        symbol="BTCUSDT",
        open_time=BASE_TIME,
        open=Decimal("100000.00"),
        high=Decimal("100050.00"),
        low=Decimal("99980.00"),
        close=Decimal("100020.00"),
    )


@pytest.mark.parametrize(
    "raw",
    [
        "bozuk json",
        "[]",
        json.dumps({"stream": "x"}),
        json.dumps({"data": {"e": "bookTicker", "s": "BTCUSDT"}}),
        make_ws_kline(symbol="DOGEUSDT"),
        make_ws_kline(interval="5m"),
        make_ws_kline(o="0"),
        make_ws_kline(o="100", h="95", lo="99", c="98"),
        make_ws_kline(c="NaN"),
    ],
)
def test_parse_kline_message_rejects_bad_messages(raw):
    assert parse_kline_message(raw, allowed=set(SYMBOLS)) is None


def test_candle_store_upsert_updates_open_candle_and_caps_size():
    store = CandleStore(max_candles=3)
    for i in range(4):
        store.upsert(
            Candle(
                "BTCUSDT",
                BASE_TIME + timedelta(minutes=i),
                Decimal("100"),
                Decimal("105"),
                Decimal("99"),
                Decimal(str(100 + i)),
            )
        )
    candles = store.get_candles("BTCUSDT", limit=10)
    assert len(candles) == 3
    assert [c.open_time for c in candles] == [
        BASE_TIME + timedelta(minutes=1),
        BASE_TIME + timedelta(minutes=2),
        BASE_TIME + timedelta(minutes=3),
    ]

    # Aynı dakikanın açık mumu güncellenir (yeni kayıt açılmaz)
    updated = Candle(
        "BTCUSDT",
        BASE_TIME + timedelta(minutes=3),
        Decimal("100"),
        Decimal("108"),
        Decimal("98"),
        Decimal("107"),
    )
    store.upsert(updated)
    latest = store.get_candles("BTCUSDT", limit=2)
    assert len(latest) == 2
    assert latest[-1] == updated


@pytest.mark.asyncio
async def test_sync_candles_loads_300_candles_and_tolerates_partial_error():
    def handler(request: httpx.Request) -> httpx.Response:
        sym = request.url.params.get("symbol")
        limit = int(request.url.params.get("limit", "300"))
        assert request.url.path == "/api/v3/klines"
        assert request.url.params.get("interval") == "1m"
        if sym == "ETHUSDT":
            return httpx.Response(503, json={"msg": "temporary outage"})
        rows = [make_rest_row(i) for i in range(limit)]
        return httpx.Response(200, json=rows)

    store = CandleStore(max_candles=300)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        loaded = await sync_candles(
            symbols=["BTCUSDT", "ETHUSDT"], limit=300, store=store, client=client
        )

    assert loaded == 1
    assert len(store.get_candles("BTCUSDT", limit=300)) == 300
    assert store.get_candles("ETHUSDT", limit=300) == []


@pytest.mark.asyncio
async def test_kline_stream_updates_store_from_local_fake_binance():
    seen_paths: list[str] = []
    frames = [
        make_ws_kline("BTCUSDT", minute_offset=0, o="100", h="101", lo="99", c="100.5"),
        "bozuk mesaj",
        make_ws_kline("BTCUSDT", minute_offset=0, o="100", h="103", lo="99", c="102.5"),
        make_ws_kline("BTCUSDT", minute_offset=1, o="102.5", h="104", lo="102", c="103"),
        make_ws_kline("DOGEUSDT", minute_offset=0, o="1", h="2", lo="0.5", c="1.5"),
    ]

    async def fake_binance(connection):
        seen_paths.append(connection.request.path)
        for frame in frames:
            await connection.send(frame)

    store = CandleStore()
    async with serve(fake_binance, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        stream = BinanceKlineStream(
            symbols=SYMBOLS,
            ws_url=f"ws://127.0.0.1:{port}",
            store=store,
        )
        await stream.run()

    assert seen_paths == ["/stream?streams=btcusdt@kline_1m/ethusdt@kline_1m"]
    btc = store.get_candles("BTCUSDT", limit=10)
    assert len(btc) == 2
    assert btc[0].close == Decimal("102.5")
    assert btc[1].open_time == BASE_TIME + timedelta(minutes=1)
    assert store.get_candles("DOGEUSDT", limit=10) == []


@pytest.mark.asyncio
async def test_kline_stream_run_forever_stops_on_cancellation():
    def failing_connect(url, **kwargs):
        raise ConnectionResetError("Bağlantı koptu")

    stream = BinanceKlineStream(
        symbols=["BTCUSDT"],
        ws_url="ws://127.0.0.1:9999",
        store=CandleStore(),
        connect=failing_connect,
    )
    task = asyncio.create_task(stream.run_forever(base_delay=0.01))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stream.is_connected is False


@pytest.mark.asyncio
async def test_get_market_candles_api_success_limit_and_errors():
    store = CandleStore()
    for i in range(5):
        store.upsert(
            Candle(
                symbol="BTCUSDT",
                open_time=BASE_TIME + timedelta(minutes=i),
                open=Decimal(str(100000 + i)),
                high=Decimal(str(100010 + i)),
                low=Decimal(str(99990 + i)),
                close=Decimal(str(100005 + i)),
            )
        )

    app.dependency_overrides[get_candle_store] = lambda: store
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Varsayılan limit=300 ve küçük harf sembol
            resp = await client.get("/markets/btcusdt/candles")
            assert resp.status_code == 200
            data = resp.json()
            assert len(data) == 5
            assert data[0] == {
                "open_time": iso_utc(BASE_TIME),
                "open": "100000.00000000",
                "high": "100010.00000000",
                "low": "99990.00000000",
                "close": "100005.00000000",
            }

            # limit=2 son 2 mumu artan sırada döner
            resp_limit = await client.get("/markets/BTCUSDT/candles?limit=2")
            assert resp_limit.status_code == 200
            sliced = resp_limit.json()
            assert len(sliced) == 2
            assert sliced[0]["open_time"] == iso_utc(BASE_TIME + timedelta(minutes=3))
            assert sliced[1]["open_time"] == iso_utc(BASE_TIME + timedelta(minutes=4))

            # Geçerli sembol ama henüz mum yok → 200 []
            resp_empty = await client.get("/markets/ETHUSDT/candles?limit=300")
            assert resp_empty.status_code == 200
            assert resp_empty.json() == []

            # Desteklenmeyen sembol → 404 SYMBOL_NOT_FOUND
            resp_404 = await client.get("/markets/PEPEUSDT/candles")
            assert resp_404.status_code == 404
            assert resp_404.json()["error"]["code"] == "SYMBOL_NOT_FOUND"

            # Geçersiz limit → 422
            assert (await client.get("/markets/BTCUSDT/candles?limit=0")).status_code == 422
            assert (await client.get("/markets/BTCUSDT/candles?limit=501")).status_code == 422
    finally:
        app.dependency_overrides.clear()
