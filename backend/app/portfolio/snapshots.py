"""Portföy anlık görüntü (snapshot) kaydedici ve geçmiş sorgusu (K3 · görev 3.11).

Kurallar:
- Dakikada bir tüm hesapların toplam portföy değeri (equity) `portfolio_snapshots` tablosuna
  yazılır.
- Açık pozisyonu olan hesapta herhangi bir sembolün fiyatı bayatsa (`QuoteStale`), o hesap için
  o dakikanın kaydı atlanır; asla fiyat/değer uydurulmaz.
- Tüm hesaplar Decimal ve app/money.py (q8, mul, fmt) üzerinden yapılır; asla float kullanılmaz.
"""

import asyncio
import logging
import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.market.clock import Clock, SystemClock, iso_utc
from app.models import Account, PortfolioSnapshot, Position
from app.money import fmt, q8
from app.orders.quotes import QuoteSource, QuoteStale, get_quote_source
from app.portfolio.schemas import PortfolioHistoryPoint
from app.portfolio.service import PositionInput, value_portfolio

logger = logging.getLogger(__name__)

DEFAULT_SNAPSHOT_INTERVAL_SECONDS = 60.0

HistoryRange = Literal["1h", "1d", "7d", "30d"]

RANGE_DELTAS: dict[HistoryRange, timedelta] = {
    "1h": timedelta(hours=1),
    "1d": timedelta(days=1),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}


async def take_portfolio_snapshots(
    session: AsyncSession,
    quotes: QuoteSource,
    clock: Clock,
) -> int:
    """Tüm hesapların güncel portföy değerini (equity) hesaplayıp portfolio_snapshots'a yazar.

    Açık pozisyonlardan herhangi biri için taze fiyat yoksa (`QuoteStale`) o hesabın kaydı atlanır.
    Yazılan kayıt sayısını döner.
    """
    now = clock.now()
    accounts = (await session.execute(select(Account))).scalars().all()
    if not accounts:
        return 0

    pos_rows = (
        await session.execute(select(Position).where(Position.quantity > 0))
    ).scalars().all()
    positions_by_account: dict[uuid.UUID, list[Position]] = defaultdict(list)
    for row in pos_rows:
        positions_by_account[row.account_id].append(row)

    written = 0
    for account in accounts:
        acct_positions = positions_by_account.get(account.id, [])
        if not acct_positions:
            equity = q8(account.cash)
        else:
            bids: dict[str, Decimal] = {}
            stale = False
            for pos in acct_positions:
                try:
                    bids[pos.symbol] = quotes.get_tradeable_quote(pos.symbol).bid
                except QuoteStale:
                    stale = True
                    break
            if stale:
                logger.debug(
                    "Hesap %s için taze fiyat yok, dakikalık portföy kaydı atlandı.",
                    account.id,
                )
                continue
            inputs = [
                PositionInput(
                    symbol=pos.symbol,
                    quantity=pos.quantity,
                    cost_basis=pos.cost_basis,
                )
                for pos in acct_positions
            ]
            valuation = value_portfolio(
                cash=account.cash,
                realized_pnl=Decimal("0"),
                positions=inputs,
                bids=bids,
                valued_at=now,
            )
            equity = valuation.equity

        session.add(PortfolioSnapshot(account_id=account.id, equity=equity, taken_at=now))
        written += 1

    if written > 0:
        await session.commit()
    return written


async def run_snapshot_loop(
    quotes_factory: Callable[[], QuoteSource] = get_quote_source,
    clock_factory: Callable[[], Clock] = SystemClock,
    session_factory=SessionLocal,
    interval_seconds: float = DEFAULT_SNAPSHOT_INTERVAL_SECONDS,
) -> None:
    """Her `interval_seconds` (varsayılan 60 sn) aralıkla portföy anlık görüntüsü kaydeder."""
    logger.info("Portföy anlık görüntü zamanlayıcısı başladı (aralık: %.1fs).", interval_seconds)
    try:
        while True:
            await asyncio.sleep(interval_seconds)
            try:
                async with session_factory() as session:
                    count = await take_portfolio_snapshots(
                        session=session,
                        quotes=quotes_factory(),
                        clock=clock_factory(),
                    )
                if count > 0:
                    logger.debug("Portföy anlık görüntüsü kaydedildi: %d hesap", count)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Portföy anlık görüntüsü alınırken hata: %r", exc)
    except asyncio.CancelledError:
        logger.info("Portföy anlık görüntü zamanlayıcısı durduruldu.")
        raise


async def get_portfolio_history(
    session: AsyncSession,
    user_id: uuid.UUID,
    range_key: HistoryRange,
    clock: Clock,
) -> list[PortfolioHistoryPoint]:
    """Kullanıcının belirtilen zaman aralığındaki portföy değeri geçmişini artan sırada döner."""
    account = (
        await session.execute(select(Account).where(Account.user_id == user_id))
    ).scalar_one()

    since = clock.now() - RANGE_DELTAS[range_key]
    rows = (
        await session.execute(
            select(PortfolioSnapshot)
            .where(
                PortfolioSnapshot.account_id == account.id,
                PortfolioSnapshot.taken_at >= since,
            )
            .order_by(PortfolioSnapshot.taken_at.asc())
        )
    ).scalars().all()

    return [
        PortfolioHistoryPoint(
            taken_at=iso_utc(row.taken_at),
            equity=fmt(row.equity),
        )
        for row in rows
    ]
