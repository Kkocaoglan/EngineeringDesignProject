"""ReplayProvider uçtan uca akış ve kesinti/toparlanma testleri (K3 · görev 3.12 / Kapı 3).

Tamamı internetsiz çalışır:
1. ReplayProvider'ın gerçek zamanlı oynatma döngüsünde FakeClock + monkeypatch sleep ile uyku
   sonrası güncel zaman damgası ürettiği ve dosya bitince başa sardığı doğrulanır.
2. BinanceProvider'ın ping_interval/ping_timeout ile bağlandığı ve yarı-açık (sessiz) kopuşta
   otomatik toparlandığı doğrulanır.
3. Kesinti → emirlerin 409 QUOTE_STALE ile kapanması (DB değişmeden) → yeniden bağlanma →
   emirlerin 201 ile tekrar açılması uçtan uca doğrulanır.
"""

import asyncio
import json
import uuid
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed, ConnectionClosedError
from websockets.frames import Close

from app.config import Settings
from app.main import app
from app.market.binance import PING_INTERVAL, PING_TIMEOUT, BinanceProvider
from app.market.guard import QuoteGuard
from app.market.provider import QuoteStore
from app.market.replay import ReplayProvider
from app.orders.quotes import get_quote_source
from app.stream.router import generate_stream_events
from tests.conftest import count_rows
from tests.fake_clock import FakeClock

NOW = datetime(2026, 10, 18, 12, 0, 0, tzinfo=UTC)
PASSWORD = "guclu-sifre-123"


def _ws_ticker(symbol: str = "BTCUSDT", bid: str = "100000.00", ask: str = "100010.00") -> str:
    return json.dumps(
        {
            "stream": f"{symbol.lower()}@bookTicker",
            "data": {
                "u": 1001,
                "s": symbol,
                "b": bid,
                "B": "5.0",
                "a": ask,
                "A": "5.0",
            },
        }
    )


async def _login(client, email: str = "kesinti@example.com") -> None:
    await client.post("/auth/register", json={"email": email, "password": PASSWORD})
    resp = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200


async def _place_buy(client, qty: str = "0.01"):
    return await client.post(
        "/orders",
        headers={"Idempotency-Key": str(uuid.uuid4())},
        json={"symbol": "BTCUSDT", "side": "BUY", "quantity": qty},
    )


@pytest.mark.asyncio
async def test_replay_provider_loops_and_stamps_fresh_time_after_sleep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """FakeClock + monkeypatched sleep: 4 sn uyku sonrasında bile received_at == clock.now()
    (yaş 0.0 sn) olur; düzeltme olmasaydı yaş 4.0 sn çıkardı. Dosya bitince başa sarar."""
    fixture = tmp_path / "loop.jsonl"
    fixture.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "received_at": "2026-10-18T12:00:00.000Z",
                        "stream": "btcusdt@bookTicker",
                        "data": {
                            "s": "BTCUSDT",
                            "b": "100000.00",
                            "B": "5",
                            "a": "100010.00",
                            "A": "5",
                        },
                    }
                ),
                json.dumps(
                    {
                        "received_at": "2026-10-18T12:00:04.000Z",
                        "stream": "btcusdt@bookTicker",
                        "data": {
                            "s": "BTCUSDT",
                            "b": "100050.00",
                            "B": "5",
                            "a": "100060.00",
                            "A": "5",
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    clock = FakeClock(NOW)
    stop_after = 3

    class RecordingStore(QuoteStore):
        def __init__(self) -> None:
            super().__init__()
            self.history: list[tuple[str, float]] = []

        def update(self, quote) -> None:
            super().update(quote)
            age = (clock.now() - quote.received_at).total_seconds()
            self.history.append((str(quote.bid), age))
            if len(self.history) >= stop_after:
                raise asyncio.CancelledError()

    async def fake_sleep(seconds: float) -> None:
        clock.advance(seconds)

    monkeypatch.setattr("app.market.replay.asyncio.sleep", fake_sleep)

    store = RecordingStore()
    provider = ReplayProvider(
        fixture_path=fixture,
        symbols=["BTCUSDT"],
        clock=clock,
        store=store,
        loop_playback=True,
        speed=1.0,
    )

    with pytest.raises(asyncio.CancelledError):
        await provider.run()

    assert [b for b, _ in store.history] == ["100000.00", "100050.00", "100000.00"]
    # 4 sn'lik uykudan hemen sonra damgalandığı için yaş tam 0.0 sn olmalı
    assert [age for _, age in store.history] == [0.0, 0.0, 0.0]


@pytest.mark.asyncio
async def test_replay_mode_end_to_end_order_and_replay_status(client, assets):
    """MARKET_SOURCE=replay akışında run() store'u doldurur ve tazeler; emirler 201 döner,
    SSE source='replay' yayınlar."""
    await _login(client, "replay@example.com")
    clock = FakeClock(NOW)
    store = QuoteStore()
    provider = ReplayProvider(
        symbols=["BTCUSDT", "ETHUSDT"], clock=clock, store=store, speed=100.0, loop_playback=True
    )
    guard = QuoteGuard(
        store=store,
        clock=clock,
        stale_seconds=5,
        symbols=["BTCUSDT", "ETHUSDT"],
        provider=provider,
        source="replay",
    )

    prev_override = app.dependency_overrides.get(get_quote_source)
    app.dependency_overrides[get_quote_source] = lambda: guard
    runner = asyncio.create_task(provider.run())
    try:
        # load_snapshot() çağrılmadan run() kendi başına store'u doldurmalı
        for _ in range(100):
            if (
                provider.is_connected
                and guard.is_tradeable("BTCUSDT")
                and guard.is_tradeable("ETHUSDT")
            ):
                break
            await asyncio.sleep(0.01)
        assert provider.is_connected is True
        assert guard.is_tradeable("BTCUSDT") is True
        assert guard.is_tradeable("ETHUSDT") is True

        # Saati bayatlama eşiğinin ötesine ileri al; run() iki sembolü de tazelemeli
        clock.advance(10)
        refreshed = False
        for _ in range(100):
            btc = store.get("BTCUSDT")
            eth = store.get("ETHUSDT")
            if (
                btc is not None
                and eth is not None
                and btc.received_at >= clock.now()
                and eth.received_at >= clock.now()
            ):
                refreshed = True
                break
            await asyncio.sleep(0.01)
        assert refreshed is True

        resp = await _place_buy(client, "0.001")
        assert resp.status_code == 201

        settings = Settings(
            database_url="postgresql+asyncpg://app:x@localhost:5432/none",
            secret_key="test-secret-key-at-least-32-characters-long",
            symbols="BTCUSDT,ETHUSDT",
            market_source="replay",
        )
        gen = generate_stream_events(
            settings=settings, store=store, provider=provider, clock=clock, interval_seconds=0
        )
        try:
            status_chunk = await anext(gen)
            status = json.loads(status_chunk.split("data: ")[1])
            assert status == {"state": "HEALTHY", "source": "replay", "symbols_closed": []}
        finally:
            await gen.aclose()
    finally:
        runner.cancel()
        with suppress(asyncio.CancelledError):
            await runner
        if prev_override is None:
            app.dependency_overrides.pop(get_quote_source, None)
        else:
            app.dependency_overrides[get_quote_source] = prev_override


@pytest.mark.asyncio
async def test_binance_provider_configures_ping_and_recovers_from_half_open_timeout():
    """BinanceProvider ping_interval/ping_timeout parametrelerini geçirir ve yarı-açık
    (1011 keepalive ping timeout) kopuşu sonrası otomatik yeniden bağlanıp yeni fiyatı yazar."""
    seen_kwargs: list[dict] = []
    attempts = 0
    disconnected_between = False
    recovered = asyncio.Event()

    class SilentDropSocket:
        def __init__(self, should_timeout: bool, bid: str, ask: str) -> None:
            self._should_timeout = should_timeout
            self._bid = bid
            self._ask = ask
            self._sent = False

        def __aiter__(self):
            return self

        async def __anext__(self) -> str:
            if not self._sent:
                self._sent = True
                return _ws_ticker("BTCUSDT", bid=self._bid, ask=self._ask)
            if self._should_timeout:
                raise ConnectionClosedError(
                    rcvd=Close(1011, "keepalive ping timeout"),
                    sent=None,
                )
            recovered.set()
            await asyncio.sleep(3600)
            raise StopAsyncIteration

    store = QuoteStore()
    provider: BinanceProvider

    @asynccontextmanager
    async def fake_connect(_url: str, **kwargs):
        nonlocal attempts, disconnected_between
        seen_kwargs.append(kwargs)
        attempts += 1
        if attempts == 2:
            disconnected_between = not provider.is_connected
            yield SilentDropSocket(should_timeout=False, bid="100500.00", ask="100510.00")
        else:
            yield SilentDropSocket(should_timeout=True, bid="100000.00", ask="100010.00")

    provider = BinanceProvider(
        symbols=["BTCUSDT"],
        ws_url="ws://127.0.0.1:9999",
        clock=FakeClock(NOW),
        store=store,
        connect=fake_connect,
    )
    task = asyncio.create_task(provider.run_forever(base_delay=0.02, max_delay=0.05))
    try:
        await asyncio.wait_for(recovered.wait(), timeout=2.0)
        assert attempts == 2
        assert disconnected_between is True
        assert seen_kwargs[0]["ping_interval"] == PING_INTERVAL
        assert seen_kwargs[0]["ping_timeout"] == PING_TIMEOUT
        assert provider.is_connected is True
        latest = store.get("BTCUSDT")
        assert latest is not None
        assert latest.bid == Decimal("100500.00")
        assert latest.ask == Decimal("100510.00")
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
async def test_outage_closes_orders_and_reconnect_reopens_them(client, assets):
    """Kesinti ve toparlanma döngüsü (deterministik FakeClock ile):
    1) Bağlıyken emir 201 döner.
    2) Sessiz bayatlama (soket açık ama yeni fiyat gelmiyor): FakeClock +6 sn ilerletilince
       emir 409 QUOTE_STALE ile reddedilir ve DB değişmez.
    3) Bağlantı koptuğunda emir yine 409 QUOTE_STALE ile reddedilir ve DB değişmez.
    4) Bağlantı geri gelince BinanceProvider otomatik bağlanır ve emir yeniden 201 döner.
    """
    await _login(client)
    store = QuoteStore()
    clock = FakeClock(NOW)
    drop_event = asyncio.Event()
    network_up = True
    connection_count = 0

    def controlled_connect(url, **kwargs):
        if not network_up:
            raise ConnectionRefusedError("Ağ kesik")
        return ws_connect(url, **kwargs)

    async def fake_binance(connection):
        nonlocal connection_count
        connection_count += 1
        with suppress(ConnectionClosed):
            if connection_count == 1:
                await connection.send(_ws_ticker("BTCUSDT", bid="100000.00", ask="100010.00"))
                await drop_event.wait()
                return  # 1. bağlantı kopar
            await connection.send(_ws_ticker("BTCUSDT", bid="100020.00", ask="100030.00"))
            while True:
                await asyncio.sleep(0.05)
                await connection.send(_ws_ticker("BTCUSDT", bid="100020.00", ask="100030.00"))

    async with serve(fake_binance, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        provider = BinanceProvider(
            symbols=["BTCUSDT"],
            ws_url=f"ws://127.0.0.1:{port}",
            clock=clock,
            store=store,
            connect=controlled_connect,
        )
        guard = QuoteGuard(
            store=store,
            clock=clock,
            stale_seconds=5,
            symbols=["BTCUSDT"],
            provider=provider,
            source="live",
        )
        prev_override = app.dependency_overrides.get(get_quote_source)
        app.dependency_overrides[get_quote_source] = lambda: guard
        runner = asyncio.create_task(provider.run_forever(base_delay=0.05, max_delay=0.1))
        try:
            for _ in range(50):
                if guard.is_tradeable("BTCUSDT"):
                    break
                await asyncio.sleep(0.02)
            assert guard.state == "HEALTHY"
            r_before = await _place_buy(client, "0.01")
            assert r_before.status_code == 201

            # Sessiz bayatlama: soket hala açık ama 6 sn boyunca yeni fiyat gelmedi
            rows_before = await count_rows()
            clock.advance(6)
            assert provider.is_connected is True
            assert guard.state == "DOWN"
            assert guard.is_tradeable("BTCUSDT") is False
            r_silent_stale = await _place_buy(client, "0.01")
            assert r_silent_stale.status_code == 409
            assert r_silent_stale.json()["error"]["code"] == "QUOTE_STALE"
            assert await count_rows() == rows_before

            # Temiz bağlantı kopuşu
            network_up = False
            drop_event.set()
            for _ in range(50):
                if not provider.is_connected:
                    break
                await asyncio.sleep(0.01)
            assert provider.is_connected is False
            assert guard.state == "DOWN"
            r_during = await _place_buy(client, "0.01")
            assert r_during.status_code == 409
            assert r_during.json()["error"]["code"] == "QUOTE_STALE"
            assert await count_rows() == rows_before

            # Yeniden bağlanma
            network_up = True
            for _ in range(100):
                if connection_count >= 2 and guard.is_tradeable("BTCUSDT"):
                    break
                await asyncio.sleep(0.02)
            assert connection_count >= 2
            assert provider.is_connected is True
            assert guard.state == "HEALTHY"
            r_after = await _place_buy(client, "0.01")
            assert r_after.status_code == 201
        finally:
            drop_event.set()
            runner.cancel()
            with suppress(asyncio.CancelledError):
                await runner
            if prev_override is None:
                app.dependency_overrides.pop(get_quote_source, None)
            else:
                app.dependency_overrides[get_quote_source] = prev_override
