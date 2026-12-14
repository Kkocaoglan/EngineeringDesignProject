"""10 senaryolu para doğruluk testi (K3 · görev 3.14 / Kapı 4 ★).

Her senaryo `tests/fixtures/scenarios.csv` dosyasından okunur ve gerçek PostgreSQL +
`execute_order` + `build_portfolio` + `reconcile` akışı üzerinden uçtan uca doğrulanır.
Beklenen tüm sayılar elle ve bağımsız Decimal(60) + ROUND_HALF_EVEN hesabıyla doğrulanmıştır.
"""

import csv
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from app.db import SessionLocal, engine
from app.errors import AppError
from app.market.provider import QuoteStore
from app.orders.service import OrderRequest, execute_order
from app.portfolio.service import build_portfolio
from app.reconcile import reconcile
from tests.fake_clock import FakeClock

SCENARIOS_CSV = Path(__file__).parent / "fixtures" / "scenarios.csv"
NOW = datetime(2026, 10, 18, 12, 0, 0, tzinfo=UTC)


def _load_scenarios() -> list[dict[str, str]]:
    with SCENARIOS_CSV.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _parse_positions(raw: str) -> list[dict[str, str]]:
    if not raw.strip():
        return []
    result: list[dict[str, str]] = []
    for item in raw.split("|"):
        symbol, qty, avg_cost, mv, unr = item.split(":")
        result.append(
            {
                "symbol": symbol,
                "quantity": qty,
                "avg_cost": avg_cost,
                "market_value": mv,
                "unrealized_pnl": unr,
            }
        )
    return result


SCENARIOS = _load_scenarios()


def test_scenarios_csv_has_ten_distinct_scenarios():
    ids = [row["scenario_id"] for row in SCENARIOS]
    assert len(ids) == 10
    assert len(set(ids)) == 10


@pytest.mark.asyncio
@pytest.mark.parametrize("row", SCENARIOS, ids=[r["scenario_id"] for r in SCENARIOS])
async def test_money_accuracy_scenario(row: dict[str, str], user_id, quotes):
    """CSV'deki her işlem adımını gerçek emir motorundan geçirir, portföy çıktısını
    elle hesaplanmış beklenen değerlerle birebir karşılaştırır ve mutabakatı denetler."""
    actual_fees: list[str] = []
    for step in row["steps"].split("|"):
        symbol, side, qty, bid, ask = step.split(":")
        quotes.set(symbol, bid=bid, ask=ask)
        req = OrderRequest(
            idempotency_key=uuid.uuid4(),
            symbol=symbol,
            side=side,  # type: ignore[arg-type]
            quantity=Decimal(qty),
        )
        async with SessionLocal() as session:
            result = await execute_order(session, user_id, req, quotes)
        actual_fees.append(result["fee"])

    expected_fees_raw = row["expected_step_fees"].strip()
    if expected_fees_raw:
        assert actual_fees == expected_fees_raw.split("|")

    # Kırıntı (dust) veya kural ihlali beklenen ekstra adım varsa reddedildiğini doğrula
    rejected = row["expected_rejected_step"].strip()
    if rejected:
        symbol, side, qty, bid, ask, expected_code = rejected.split(":")
        quotes.set(symbol, bid=bid, ask=ask)
        req = OrderRequest(
            idempotency_key=uuid.uuid4(),
            symbol=symbol,
            side=side,  # type: ignore[arg-type]
            quantity=Decimal(qty),
        )
        with pytest.raises(AppError) as exc_info:
            async with SessionLocal() as session:
                await execute_order(session, user_id, req, quotes)
        assert exc_info.value.code == expected_code

    # Değerleme fiyatlarını ayarla
    for val in row["valuation_bids"].split("|"):
        symbol, bid = val.split(":")
        ask = str(Decimal(bid) + Decimal("10"))
        quotes.set(symbol, bid=bid, ask=ask)

    async with SessionLocal() as session:
        portfolio = await build_portfolio(
            session=session,
            user_id=user_id,
            store=QuoteStore(),
            quotes=quotes,
            clock=FakeClock(NOW),
        )

    assert portfolio.cash == row["expected_cash"]
    assert portfolio.equity == row["expected_equity"]
    assert portfolio.realized_pnl == row["expected_realized_pnl"]
    assert portfolio.unrealized_pnl == row["expected_unrealized_pnl"]
    assert [p.model_dump() for p in portfolio.positions] == _parse_positions(
        row["expected_positions"]
    )

    # Her senaryo sonunda muhasebe mutabakatı 0 tutarsızlık vermeli
    async with engine.connect() as conn:
        assert await reconcile(conn) == []
