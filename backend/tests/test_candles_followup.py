"""Mum geçmişi devam testleri (K3 · Issue #72):
1. BinanceKlineStream kopup yeniden bağlanınca arada kaçan dakikalar REST klines ile mevcut
   geçmişi kırpmadan birleştirilerek doldurulur; ilk sağlıklı bağlantıda gereksiz REST yapılmaz.
2. Backfill hatasında sağlıklı WebSocket akışı kopmaz; açılışta ağ yokken (ilk bağlantı hatası
   veya boş store) ilk başarılı bağlantıda backfill tetiklenir.
3. Dakika sınırı yarışında kuyrukta bekleyen eski dakikanın WS karesi REST'in kapanmış mumunu
   ezmez.
4. MARKET_SOURCE=replay ve random modlarında QuoteStore dinleyicisiyle 1m mumlar üretilir ve
   dinleyici hataları QuoteStore.update() çağrısını kırmaz.
"""

import asyncio
import json
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from app.config import Settings
from app.main import app, lifespan
from app.market.candles import BinanceKlineStream, Candle, CandleStore, get_candle_store
from app.market.provider import QuoteStore, get_quote_store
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
async def test_kline_stream_backfills_on_reconnect_without_clipping_history():
    """İlk bağlantıda REST çağrılmaz (rest_calls == 0); kopup yeniden bağlanınca tam 1 kez
    REST çağrılır, eski geçmiş (ör. 100 dk önceki mum) kırpılmadan birleştirilir."""
    rest_calls = 0
    ws_connections = 0
    done = asyncio.Event()

    def rest_handler(request: httpx.Request) -> httpx.Response:
        nonlocal rest_calls
        rest_calls += 1
        assert request.url.path == "/api/v3/klines"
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
                return  # Kopuş! (1, 2, 3. dakikalar kaçıyor)
            await connection.send(_ws_kline(4, "100400"))
            await done.wait()

    # Önceden bellekte bulunan daha eski bir mum (-10 dk): yeniden bağlanınca silinmemeli
    old_candle = Candle(
        "BTCUSDT",
        BASE_TIME - timedelta(minutes=10),
        Decimal("99000"),
        Decimal("99100"),
        Decimal("98900"),
        Decimal("99050"),
    )
    store = CandleStore(max_candles=500)
    store.upsert(old_candle)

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
            backfill_if_empty=True,
        )
        task = asyncio.create_task(stream.run_forever(base_delay=0.05, max_delay=0.1))
        try:
            for _ in range(100):
                if len(store.get_candles("BTCUSDT", limit=10)) >= 6:
                    break
                await asyncio.sleep(0.02)
            candles = store.get_candles("BTCUSDT", limit=10)
            assert ws_connections == 2
            assert rest_calls == 1  # İlk bağlantıda değil, sadece yeniden bağlanmada 1 kez
            assert candles[0] == old_candle  # Eski geçmiş kırpılmadı
            assert [c.open_time for c in candles[1:]] == [
                BASE_TIME + timedelta(minutes=i) for i in range(5)
            ]
        finally:
            done.set()
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


@pytest.mark.asyncio
async def test_backfill_error_does_not_drop_healthy_websocket():
    """Backfill sırasında REST 503/hata verirse sağlıklı WebSocket akışı kopmadan devam eder."""
    ws_connections = 0
    rest_calls = 0
    done = asyncio.Event()

    def failing_rest(_request: httpx.Request) -> httpx.Response:
        nonlocal rest_calls
        rest_calls += 1
        return httpx.Response(503, json={"msg": "unavailable"})

    async def fake_binance(connection):
        nonlocal ws_connections
        ws_connections += 1
        with suppress(ConnectionClosed):
            if ws_connections == 1:
                await connection.send(_ws_kline(0, "100000"))
                return
            await connection.send(_ws_kline(2, "100200"))
            await done.wait()

    store = CandleStore()
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(failing_rest)) as http_client,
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
                if len(store.get_candles("BTCUSDT", limit=10)) >= 2 and rest_calls >= 1:
                    break
                await asyncio.sleep(0.02)
            assert rest_calls == 1  # Backfill gerçekten tetiklendi
            assert ws_connections == 2  # REST hatası yüzünden 3. bağlantıya düşmedi
            assert stream.is_connected is True
            assert [c.close for c in store.get_candles("BTCUSDT", limit=10)] == [
                Decimal("100000"),
                Decimal("100200"),
            ]
        finally:
            done.set()
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


@pytest.mark.asyncio
async def test_slow_rest_backfill_does_not_block_or_drop_healthy_websocket():
    """REST backfill yavaş (6 sn > 5 sn PING_TIMEOUT) yanıt verirken WS okuması bloklanmaz,
    >16 kare işlenir, bağlantı kopmaz ve REST bitince geçmiş mumlar birleştirilir."""
    ws_connections = 0
    rest_calls = 0
    done = asyncio.Event()

    async def slow_rest(_request: httpx.Request) -> httpx.Response:
        nonlocal rest_calls
        rest_calls += 1
        await asyncio.sleep(6.0)
        return httpx.Response(
            200,
            json=[_rest_row(0, "100000"), _rest_row(1, "100100"), _rest_row(2, "100200")],
        )

    async def fake_binance(connection):
        nonlocal ws_connections
        ws_connections += 1
        with suppress(ConnectionClosed):
            # Varsayılan 16 karelik kuyruğu aşan 20 canlı kare gönder
            for i in range(20):
                await connection.send(_ws_kline(3, str(100300 + i)))
            await done.wait()

    store = CandleStore()
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(slow_rest)) as http_client,
        serve(fake_binance, "127.0.0.1", 0) as server,
    ):
        port = server.sockets[0].getsockname()[1]
        stream = BinanceKlineStream(
            symbols=["BTCUSDT"],
            ws_url=f"ws://127.0.0.1:{port}",
            store=store,
            http_client=http_client,
            backfill_if_empty=True,
        )
        task = asyncio.create_task(stream.run_forever(base_delay=0.05, max_delay=0.1))
        try:
            # REST henüz bitmeden (<2 sn) canlı WS kareleri store'a düşmüş olmalı
            for _ in range(100):
                live = store.get_candles("BTCUSDT", limit=10)
                if live and live[-1].close == Decimal("100319"):
                    break
                await asyncio.sleep(0.02)
            live = store.get_candles("BTCUSDT", limit=10)
            assert len(live) == 1
            assert live[0].close == Decimal("100319")

            # 6 sn'lik yavaş REST bitene kadar bekle; WS hiç kopmamış olmalı
            for _ in range(160):
                if len(store.get_candles("BTCUSDT", limit=10)) >= 4:
                    break
                await asyncio.sleep(0.05)

            assert rest_calls == 1
            assert ws_connections == 1
            assert stream.is_connected is True
            assert [c.close for c in store.get_candles("BTCUSDT", limit=10)] == [
                Decimal("100000"),
                Decimal("100100"),
                Decimal("100200"),
                Decimal("100319"),
            ]
        finally:
            done.set()
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


@pytest.mark.asyncio
async def test_partial_rest_failure_does_not_create_stale_watermark_for_failed_symbol():
    """REST bir sembolde (ETHUSDT) hata verirse o sembol için store'daki eski mumdan watermark
    üretilmez; ETHUSDT için gelen WS karesi engellenmez."""
    rest_finished = asyncio.Event()
    send_ws = asyncio.Event()
    done = asyncio.Event()

    def rest_handler(request: httpx.Request) -> httpx.Response:
        sym = request.url.params.get("symbol")
        if sym == "ETHUSDT":
            rest_finished.set()
            return httpx.Response(503, json={"msg": "error"})
        return httpx.Response(200, json=[_rest_row(0, "100000"), _rest_row(1, "100100")])

    async def fake_binance(connection):
        with suppress(ConnectionClosed):
            await send_ws.wait()
            # ETHUSDT'de store'da dakika 5 varken dakika 3 karesi geliyor (REST başarısızdı)
            await connection.send(_ws_kline(3, "3000", symbol="ETHUSDT"))
            await done.wait()

    store = CandleStore()
    store.upsert(
        Candle(
            "ETHUSDT",
            BASE_TIME + timedelta(minutes=5),
            Decimal("3050"),
            Decimal("3050"),
            Decimal("3050"),
            Decimal("3050"),
        )
    )

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(rest_handler)) as http_client,
        serve(fake_binance, "127.0.0.1", 0) as server,
    ):
        port = server.sockets[0].getsockname()[1]
        stream = BinanceKlineStream(
            symbols=["BTCUSDT", "ETHUSDT"],
            ws_url=f"ws://127.0.0.1:{port}",
            store=store,
            http_client=http_client,
            backfill_if_empty=True,
        )
        task = asyncio.create_task(stream.run())
        try:
            await asyncio.wait_for(rest_finished.wait(), timeout=2.0)
            for _ in range(50):
                if len(store.get_candles("BTCUSDT", limit=10)) == 2:
                    break
                await asyncio.sleep(0.01)
            send_ws.set()
            for _ in range(50):
                if len(store.get_candles("ETHUSDT", limit=10)) == 2:
                    break
                await asyncio.sleep(0.02)
            eth = store.get_candles("ETHUSDT", limit=10)
            assert [c.open_time for c in eth] == [
                BASE_TIME + timedelta(minutes=3),
                BASE_TIME + timedelta(minutes=5),
            ]
        finally:
            done.set()
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


@pytest.mark.asyncio
async def test_startup_offline_triggers_backfill_on_first_successful_connect():
    """Açılışta ilk bağlantı denemesi başarısız olursa veya store boşsa, ilk başarılı bağlantıda
    REST backfill otomatik çalışır."""
    rest_calls = 0
    connect_attempts = 0
    done = asyncio.Event()

    def rest_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal rest_calls
        rest_calls += 1
        return httpx.Response(200, json=[_rest_row(0, "100000"), _rest_row(1, "100100")])

    def flaky_connect(url: str, **kwargs):
        nonlocal connect_attempts
        connect_attempts += 1
        if connect_attempts == 1:
            raise ConnectionRefusedError("Açılışta ağ yok")
        return ws_connect(url, **kwargs)

    async def fake_binance(connection):
        with suppress(ConnectionClosed):
            await connection.send(_ws_kline(2, "100200"))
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
            connect=flaky_connect,
            http_client=http_client,
            backfill_if_empty=True,
        )
        task = asyncio.create_task(stream.run_forever(base_delay=0.02, max_delay=0.05))
        try:
            for _ in range(100):
                if len(store.get_candles("BTCUSDT", limit=10)) >= 3:
                    break
                await asyncio.sleep(0.02)
            assert connect_attempts == 2
            assert rest_calls == 1
            assert [c.close for c in store.get_candles("BTCUSDT", limit=10)] == [
                Decimal("100000"),
                Decimal("100100"),
                Decimal("100200"),
            ]
        finally:
            done.set()
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


@pytest.mark.asyncio
async def test_minute_boundary_race_stale_ws_frame_does_not_overwrite_rest_backfill():
    """REST backfill tamamlandıktan sonra kuyruktan gelen daha eski bir dakikanın WS karesi,
    REST'in kapanmış mumunu ezemez; güncel dakikanın WS karesi ise normal günceller."""
    rest_calls = 0
    send_ws = asyncio.Event()
    done = asyncio.Event()

    def rest_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal rest_calls
        rest_calls += 1
        return httpx.Response(200, json=[_rest_row(0, "100050"), _rest_row(1, "100100")])

    async def fake_binance(connection):
        with suppress(ConnectionClosed):
            # REST bitip watermark yazıldıktan sonra eski (0. dk) ve güncel (1. dk) kareleri gönder
            await send_ws.wait()
            await connection.send(_ws_kline(0, "99999"))
            await connection.send(_ws_kline(1, "100150"))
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
            backfill_if_empty=True,
        )
        task = asyncio.create_task(stream.run())
        try:
            # Önce REST backfill'in bitmesini bekle (deterministik sıra)
            for _ in range(100):
                if rest_calls == 1 and len(store.get_candles("BTCUSDT", limit=10)) == 2:
                    break
                await asyncio.sleep(0.01)
            assert rest_calls == 1

            send_ws.set()
            for _ in range(100):
                candles = store.get_candles("BTCUSDT", limit=10)
                if len(candles) == 2 and candles[1].close == Decimal("100150"):
                    break
                await asyncio.sleep(0.02)
            candles = store.get_candles("BTCUSDT", limit=10)
            assert candles[0].close == Decimal("100050")  # Eski WS karesi (99999) ezemedi
            assert candles[1].close == Decimal("100150")  # Güncel dakika normal güncellendi
        finally:
            send_ws.set()
            done.set()
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


@pytest.mark.asyncio
async def test_slow_rest_backfill_preserves_newer_live_ws_candle_for_open_minute():
    """REST backfill sürerken WS'ten gelen açık dakikanın güncel değeri, REST bitince
    daha eski anlık görüntüyle ezilmez (preserve_live); kapanmış önceki dakika ise doldurulur."""
    release_rest = asyncio.Event()
    done = asyncio.Event()
    rest_calls = 0

    async def slow_rest(_request: httpx.Request) -> httpx.Response:
        nonlocal rest_calls
        rest_calls += 1
        await release_rest.wait()
        # REST kapanmış 0. dk (100050) + açık 1. dk'nın eski anlık görüntüsü (100100) döner
        return httpx.Response(200, json=[_rest_row(0, "100050"), _rest_row(1, "100100")])

    async def fake_binance(connection):
        with suppress(ConnectionClosed):
            # REST henüz beklerken 1. dk için daha güncel canlı WS karesi (100199) gelir
            await connection.send(_ws_kline(1, "100199"))
            await done.wait()

    store = CandleStore()
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(slow_rest)) as http_client,
        serve(fake_binance, "127.0.0.1", 0) as server,
    ):
        port = server.sockets[0].getsockname()[1]
        stream = BinanceKlineStream(
            symbols=["BTCUSDT"],
            ws_url=f"ws://127.0.0.1:{port}",
            store=store,
            http_client=http_client,
            backfill_if_empty=True,
        )
        task = asyncio.create_task(stream.run())
        try:
            # Önce canlı WS karesinin (100199) store'a yazıldığını ve REST'in beklemede olduğunu gör
            for _ in range(100):
                live = store.get_candles("BTCUSDT", limit=10)
                if len(live) == 1 and live[0].close == Decimal("100199") and rest_calls == 1:
                    break
                await asyncio.sleep(0.01)
            assert rest_calls == 1
            assert store.get_candles("BTCUSDT", limit=10)[0].close == Decimal("100199")

            # Şimdi REST cevabını serbest bırak
            release_rest.set()
            for _ in range(100):
                if len(store.get_candles("BTCUSDT", limit=10)) == 2:
                    break
                await asyncio.sleep(0.01)

            candles = store.get_candles("BTCUSDT", limit=10)
            assert len(candles) == 2
            assert candles[0].close == Decimal("100050")  # Kapanmış 0. dk REST'ten doldu
            assert candles[1].close == Decimal("100199")  # Açık 1. dk canlı WS değeri korundu
        finally:
            release_rest.set()
            done.set()
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


@pytest.mark.asyncio
async def test_fast_symbol_watermark_is_applied_before_slow_symbol_finishes():
    """BTCUSDT REST'ten hemen dönüp ETHUSDT beklerken, BTC watermark'ı anında yazılır ve
    eski BTC WS karesi ETH'yi beklemeden engellenir."""
    release_eth = asyncio.Event()
    send_btc_ws = asyncio.Event()
    done = asyncio.Event()

    async def rest_handler(request: httpx.Request) -> httpx.Response:
        sym = request.url.params.get("symbol")
        if sym == "ETHUSDT":
            await release_eth.wait()
            return httpx.Response(200, json=[_rest_row(0, "3000"), _rest_row(1, "3010")])
        return httpx.Response(200, json=[_rest_row(0, "100050"), _rest_row(1, "100100")])

    async def fake_binance(connection):
        with suppress(ConnectionClosed):
            await send_btc_ws.wait()
            # ETH hâlâ beklemedeyken BTC için eski 0. dk (99999) + güncel 1. dk (100150) gelir
            await connection.send(_ws_kline(0, "99999", symbol="BTCUSDT"))
            await connection.send(_ws_kline(1, "100150", symbol="BTCUSDT"))
            await done.wait()

    store = CandleStore()
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(rest_handler)) as http_client,
        serve(fake_binance, "127.0.0.1", 0) as server,
    ):
        port = server.sockets[0].getsockname()[1]
        stream = BinanceKlineStream(
            symbols=["BTCUSDT", "ETHUSDT"],
            ws_url=f"ws://127.0.0.1:{port}",
            store=store,
            http_client=http_client,
            backfill_if_empty=True,
        )
        task = asyncio.create_task(stream.run())
        try:
            # BTC REST'ten hemen gelsin, ETH hâlâ boş/beklemede olsun
            for _ in range(100):
                if len(store.get_candles("BTCUSDT", limit=10)) == 2:
                    break
                await asyncio.sleep(0.01)
            assert store.get_candles("ETHUSDT", limit=10) == []

            send_btc_ws.set()
            for _ in range(100):
                btc = store.get_candles("BTCUSDT", limit=10)
                if len(btc) == 2 and btc[1].close == Decimal("100150"):
                    break
                await asyncio.sleep(0.01)

            btc = store.get_candles("BTCUSDT", limit=10)
            assert btc[0].close == Decimal("100050")  # ETH bitmeden bile BTC watermark korudu
            assert btc[1].close == Decimal("100150")
            assert store.get_candles("ETHUSDT", limit=10) == []
        finally:
            release_eth.set()
            send_btc_ws.set()
            done.set()
            task.cancel()
            with suppress(asyncio.CancelledError):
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


def test_candle_store_update_from_quote_naive_timestamp_treated_as_utc():
    """Timezone'suz (naive) received_at yerel saat yerine UTC olarak ele alınmalı."""
    store = CandleStore()
    naive_ts = datetime(2026, 10, 18, 12, 5, 37)
    candle = store.update_from_quote(
        Quote("BTCUSDT", Decimal("100"), Decimal("101"), Decimal("5"), Decimal("5"), naive_ts)
    )
    assert candle.open_time == datetime(2026, 10, 18, 12, 5, 0, tzinfo=UTC)


def test_quote_store_listener_error_does_not_break_update():
    def bad_listener(_q: Quote) -> None:
        raise RuntimeError("dinleyici arızası")

    store = QuoteStore(on_update=bad_listener)
    q = Quote("BTCUSDT", Decimal("100"), Decimal("101"), Decimal("5"), Decimal("5"), BASE_TIME)
    store.update(q)  # hata fırlatmamalı, quote hafızaya yazılmalı
    assert store.get("BTCUSDT") == q


@pytest.mark.asyncio
async def test_replay_mode_populates_candles_endpoint():
    """Replay modunda bağlanan dinleyiciyle GET /markets/{symbol}/candles boş olmayan mum döner."""
    quote_store = get_quote_store()
    candle_store = get_candle_store()
    quote_store.clear()
    candle_store.clear()
    quote_store.set_on_update(candle_store.update_from_quote)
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
        quote_store.set_on_update(None)
        quote_store.clear()
        candle_store.clear()


@pytest.mark.asyncio
async def test_random_mode_populates_candles_endpoint():
    """Random modunda bağlanan dinleyiciyle her adım 1m mumları besler."""
    quote_store = get_quote_store()
    candle_store = get_candle_store()
    quote_store.clear()
    candle_store.clear()
    quote_store.set_on_update(candle_store.update_from_quote)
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
        quote_store.set_on_update(None)
        quote_store.clear()
        candle_store.clear()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["replay", "random"])
async def test_lifespan_wires_quote_store_to_candle_store_for_replay_and_random(
    mode: str, monkeypatch: pytest.MonkeyPatch
):
    """app.main.lifespan replay ve random modlarında QuoteStore -> CandleStore bağlantısını
    gerçekten kurar ve çıkışta temizler."""
    quote_store = get_quote_store()
    candle_store = get_candle_store()
    quote_store.clear()
    candle_store.clear()
    quote_store.set_on_update(None)

    test_settings = Settings(
        database_url="postgresql+asyncpg://app:x@127.0.0.1:5432/none",
        secret_key="test-secret-key-at-least-32-characters-long",
        symbols="BTCUSDT,ETHUSDT",
        market_source=mode,
    )

    async def noop_sync_assets() -> int:
        return 0

    async def idle_snapshot_loop() -> None:
        await asyncio.sleep(3600)

    monkeypatch.setattr("app.main.settings", test_settings)
    monkeypatch.setattr("app.main.sync_assets", noop_sync_assets)
    monkeypatch.setattr("app.main.run_snapshot_loop", idle_snapshot_loop)

    try:
        async with lifespan(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.get("/markets/BTCUSDT/candles?limit=300")
            assert resp.status_code == 200
            rows = resp.json()
            assert len(rows) >= 1
            first = rows[0]
            assert Decimal(first["low"]) <= Decimal(first["open"]) <= Decimal(first["high"])
            assert Decimal(first["low"]) <= Decimal(first["close"]) <= Decimal(first["high"])
        # Lifespan çıkışında dinleyici temizlenmiş olmalı
        assert quote_store._on_update is None
    finally:
        quote_store.set_on_update(None)
        quote_store.clear()
        candle_store.clear()
