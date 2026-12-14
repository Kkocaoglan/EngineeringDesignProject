"""ReplayProvider uçtan uca akış ve kesinti/toparlanma testleri (K3 · görev 3.12 / Kapı 3).

Tamamı internetsiz çalışır:
1. ReplayProvider'ın gerçek zamanlı oynatma döngüsünde dosya bitince başa sarması ve taze zaman
   damgası üretmesi doğrulanır.
2. Yerel sahte Binance WebSocket sunucusu üzerinden kesinti → emirlerin 409 QUOTE_STALE ile
   kapanması (DB değişmeden) → yeniden bağlanma → emirlerin 201 ile tekrar açılması doğrulanır.
"""

import asyncio
import json
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

import pytest
from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from app.config import Settings
from app.main import app
from app.market.binance import BinanceProvider
from app.market.clock import SystemClock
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
async def test_replay_provider_loops_and_stamps_fresh_time_after_sleep(tmp_path: Path):
    """Gerçek zamanlı replay uyku sonrasında güncel saati yazar ve dosya bitince başa sarar."""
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
                        "received_at": "2026-10-18T12:00:00.050Z",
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

    class RecordingStore(QuoteStore):
        def __init__(self) -> None:
            super().__init__()
            self.history: list[tuple[str, float]] = []

        def update(self, quote) -> None:
            super().update(quote)
            age = (clock.now() - quote.received_at).total_seconds()
            self.history.append((str(quote.bid), age))

    store = RecordingStore()
    clock = SystemClock()
    provider = ReplayProvider(
        fixture_path=fixture,
        symbols=["BTCUSDT"],
        clock=clock,
        store=store,
        loop_playback=True,
        speed=1.0,
    )

    task = asyncio.create_task(provider.run())
    try:
        for _ in range(50):
            if len(store.history) >= 3:
                break
            await asyncio.sleep(0.02)
        bids = [b for b, _ in store.history[:3]]
        assert bids == ["100000.00", "100050.00", "100000.00"]
        # Uyku sonrasında damgalandığı için her kaydın yazıldığı andaki yaşı neredeyse 0 sn
        assert all(age < 0.05 for _, age in store.history[:3])
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
async def test_replay_mode_end_to_end_order_and_replay_status(client, assets):
    """MARKET_SOURCE=replay akışında emirler 201 ile geçer ve SSE source='replay' yayınlar."""
    await _login(client, "replay@example.com")
    clock = FakeClock(NOW)
    store = QuoteStore()
    provider = ReplayProvider(symbols=["BTCUSDT", "ETHUSDT"], clock=clock, store=store)
    provider._connected = True
    provider.load_snapshot()
    guard = QuoteGuard(
        store=store,
        clock=clock,
        stale_seconds=5,
        symbols=["BTCUSDT", "ETHUSDT"],
        provider=provider,
        source="replay",
    )

    app.dependency_overrides[get_quote_source] = lambda: guard
    try:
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
        status_chunk = await anext(gen)
        status = json.loads(status_chunk.split("data: ")[1])
        assert status == {"state": "HEALTHY", "source": "replay", "symbols_closed": []}
        await gen.aclose()
    finally:
        app.dependency_overrides.pop(get_quote_source, None)


@pytest.mark.asyncio
async def test_outage_closes_orders_and_reconnect_reopens_them(client, assets):
    """Kesinti ve toparlanma döngüsü:
    1) Bağlıyken emir 201 döner.
    2) Bağlantı koptuğunda emir 409 QUOTE_STALE ile reddedilir ve DB'de satır değişmez.
    3) Bağlantı geri gelince BinanceProvider otomatik bağlanır ve emir yeniden 201 döner.
    """
    await _login(client)
    store = QuoteStore()
    clock = SystemClock()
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
            await connection.send(_ws_ticker("BTCUSDT", bid="100000.00", ask="100010.00"))
            if connection_count == 1:
                await drop_event.wait()
                return  # 1. bağlantı kopar
            # 2. bağlantı toparlanma sonrası canlı kalır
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
        app.dependency_overrides[get_quote_source] = lambda: guard
        runner = asyncio.create_task(provider.run_forever(base_delay=0.05, max_delay=0.1))
        try:
            # 1) İlk bağlantıyı bekle ve emir ver (201)
            for _ in range(50):
                if guard.is_tradeable("BTCUSDT"):
                    break
                await asyncio.sleep(0.02)
            assert guard.state == "HEALTHY"
            r_before = await _place_buy(client, "0.01")
            assert r_before.status_code == 201

            # 2) Kesinti tetikle → ağ kapalıyken emirler kapanır (409 QUOTE_STALE, DB değişmez)
            rows_before = await count_rows()
            network_up = False
            drop_event.set()
            for _ in range(50):
                if guard.state == "DOWN":
                    break
                await asyncio.sleep(0.01)
            assert guard.state == "DOWN"
            r_during = await _place_buy(client, "0.01")
            assert r_during.status_code == 409
            assert r_during.json()["error"]["code"] == "QUOTE_STALE"
            assert await count_rows() == rows_before

            # 3) Ağı geri aç → otomatik yeniden bağlanma → emirler tekrar açılır (201)
            network_up = True
            for _ in range(100):
                if connection_count >= 2 and guard.is_tradeable("BTCUSDT"):
                    break
                await asyncio.sleep(0.02)
            assert connection_count >= 2
            assert guard.state == "HEALTHY"
            r_after = await _place_buy(client, "0.01")
            assert r_after.status_code == 201
        finally:
            runner.cancel()
            with pytest.raises(asyncio.CancelledError):
                await runner
            app.dependency_overrides.pop(get_quote_source, None)
