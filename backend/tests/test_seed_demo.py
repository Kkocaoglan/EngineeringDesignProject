"""Demo seed betiği (python -m app.seed_demo) testleri (K1 · Issue #85)."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.db import engine
from app.main import app
from app.market.provider import QuoteStore, get_quote_store
from app.orders.quotes import Quote, get_quote_source
from app.ratelimit import order_limiter
from app.reconcile import reconcile
from app.seed_demo import DEFAULT_EMAIL, DEFAULT_PASSWORD, SeedError, seed
from tests.conftest import count_rows

# Başlangıç 10000 USDT · 0.02 BTC @ 100010, 0.5 ETH @ 3001, 5 SOL @ 151, sat 0.01 BTC @ 100000
# (%0.1 komisyon dahil): 10000 - 2002.2002 - 1502.0005 - 755.7550 + 999.0000 = 6739.0443
EXPECTED_CASH = Decimal("6739.04430000")


@pytest.fixture
async def demo_market(assets, quotes):
    """SOLUSDT borsa kuralı ve fiyatını ekleyip emir motoruna sahte kaynağı bağlar."""
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO assets (symbol, base_asset, quote_asset, tick_size, step_size, "
                "min_qty, min_notional) VALUES ('SOLUSDT', 'SOL', 'USDT', 0.01, 0.01, 0.01, 5)"
            )
        )
    quotes.set("SOLUSDT", bid="150", ask="151", qty="100")
    app.dependency_overrides[get_quote_source] = lambda: quotes
    try:
        yield quotes
    finally:
        app.dependency_overrides.pop(get_quote_source, None)


def _store_quote(store: QuoteStore, symbol: str, bid: str, ask: str, qty: str = "100") -> None:
    quote = Quote(
        symbol, Decimal(bid), Decimal(ask), Decimal(qty), Decimal(qty), datetime.now(UTC)
    )
    for name in ("update", "set", "put"):
        fn = getattr(store, name, None)
        if callable(fn):
            fn(quote)
            return
    raise AssertionError("QuoteStore üzerinde fiyat yazma metodu bulunamadı.")


async def _no_sleep(_seconds: float) -> None:
    return None


async def test_seed_demo_first_and_second_run_are_idempotent(demo_market):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c1:
        first = await seed(c1, DEFAULT_EMAIL, DEFAULT_PASSWORD, sleep=_no_sleep)

    assert first["email"] == DEFAULT_EMAIL
    assert first["password"] == DEFAULT_PASSWORD
    assert first["trade_count"] == 4
    assert len(first["orders"]) == 4
    assert Decimal(first["cash"]) == EXPECTED_CASH
    assert {p["symbol"]: Decimal(p["quantity"]) for p in first["positions"]} == {
        "BTCUSDT": Decimal("0.01"),
        "ETHUSDT": Decimal("0.5"),
        "SOLUSDT": Decimal("5"),
    }

    rows = await count_rows()
    assert rows["trades"] == 4
    assert rows["orders"] == 4

    async with engine.connect() as conn:
        assert await reconcile(conn) == []

    # Aynı saniyede 5 emir/sn sınırına (429) takılırsa sahte beklemede limiti sıfırla
    async def _sleep_and_reset_limit(_seconds: float) -> None:
        order_limiter.reset()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c2:
        second = await seed(c2, DEFAULT_EMAIL, DEFAULT_PASSWORD, sleep=_sleep_and_reset_limit)

    assert second["trade_count"] == 4
    assert Decimal(second["cash"]) == EXPECTED_CASH
    assert second["orders"] == first["orders"]
    assert (await count_rows())["trades"] == 4

    async with engine.connect() as conn:
        assert await reconcile(conn) == []


async def test_seed_demo_idempotent_when_prices_move(demo_market):
    store = QuoteStore()
    _store_quote(store, "BTCUSDT", bid="100000", ask="100010")
    _store_quote(store, "ETHUSDT", bid="3000", ask="3001")
    _store_quote(store, "SOLUSDT", bid="150", ask="151")
    app.dependency_overrides[get_quote_store] = lambda: store

    async def _sleep_and_reset_limit(_seconds: float) -> None:
        order_limiter.reset()

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c1:
            markets_before = {m["symbol"]: m for m in (await c1.get("/markets")).json()}
            assert Decimal(markets_before["BTCUSDT"]["ask"]) == Decimal("100010")
            first = await seed(c1, DEFAULT_EMAIL, DEFAULT_PASSWORD, sleep=_no_sleep)

        assert first["trade_count"] == 4
        assert Decimal(first["cash"]) == EXPECTED_CASH

        # İki çalıştırma arasında hem QuoteStore'da hem FakeQuoteSource'ta fiyatlar değişir
        _store_quote(store, "BTCUSDT", bid="105000", ask="105010")
        _store_quote(store, "ETHUSDT", bid="3200", ask="3201")
        _store_quote(store, "SOLUSDT", bid="170", ask="171")
        demo_market.set("BTCUSDT", bid="105000", ask="105010")
        demo_market.set("ETHUSDT", bid="3200", ask="3201")
        demo_market.set("SOLUSDT", bid="170", ask="171", qty="100")

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c2:
            markets_after = {m["symbol"]: m for m in (await c2.get("/markets")).json()}
            assert Decimal(markets_after["BTCUSDT"]["ask"]) == Decimal("105010")
            second = await seed(c2, DEFAULT_EMAIL, DEFAULT_PASSWORD, sleep=_sleep_and_reset_limit)

        assert second["trade_count"] == 4
        assert Decimal(second["cash"]) == EXPECTED_CASH
        assert second["orders"] == first["orders"]
        assert (await count_rows())["trades"] == 4
    finally:
        app.dependency_overrides.pop(get_quote_store, None)


async def test_seed_demo_retries_on_quote_stale(demo_market):
    demo_market.stale("SOLUSDT")
    waited: list[float] = []

    async def _sleep_and_recover(seconds: float) -> None:
        waited.append(seconds)
        demo_market.set("SOLUSDT", bid="150", ask="151", qty="100")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c:
        summary = await seed(c, DEFAULT_EMAIL, DEFAULT_PASSWORD, sleep=_sleep_and_recover)

    assert waited == [2.0]
    assert summary["trade_count"] == 4
    assert Decimal(summary["cash"]) == EXPECTED_CASH


async def test_seed_demo_fails_after_five_stale_attempts(demo_market):
    demo_market.stale("BTCUSDT")
    waited: list[float] = []

    async def _record_sleep(seconds: float) -> None:
        waited.append(seconds)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c:
        with pytest.raises(SeedError):
            await seed(c, DEFAULT_EMAIL, DEFAULT_PASSWORD, sleep=_record_sleep)

    assert waited == [2.0, 2.0, 2.0, 2.0]
    assert (await count_rows())["trades"] == 0
