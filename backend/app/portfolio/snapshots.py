"""Portföy anlık görüntü (snapshot) kaydedici ve geçmiş sorgusu (K3 · görev 3.11).

Kurallar:
- Dakikada bir tüm hesapların toplam portföy değeri (equity) `portfolio_snapshots` tablosuna
  yazılır.
- Hesap bakiyeleri ve açık pozisyonlar tek SQL sorgusunda (LEFT OUTER JOIN) okunarak
  READ COMMITTED altında dahi yırtık okuma (torn read) engellenir.
- Açık pozisyonu olan hesapta herhangi bir sembolün fiyatı bayatsa (`QuoteStale`), o hesap için
  o dakikanın kaydı atlanır; asla fiyat/değer uydurulmaz.
- 7d (10 dk) ve 30d (1 saat) aralıklarında PostgreSQL `date_bin` ile seyreltme yapılır.
- Tüm hesaplar Decimal ve app/money.py (q8, mul, fmt) üzerinden yapılır; asla float kullanılmaz.
"""

import asyncio
import logging
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import and_, func, select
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
_BIN_ORIGIN = datetime(2000, 1, 1, tzinfo=UTC)

HistoryRange = Literal["1h", "1d", "7d", "30d"]

RANGE_DELTAS: dict[HistoryRange, timedelta] = {
    "1h": timedelta(hours=1),
    "1d": timedelta(days=1),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}

BUCKET_INTERVALS: dict[HistoryRange, timedelta | None] = {
    "1h": None,
    "1d": None,
    "7d": timedelta(minutes=10),
    "30d": timedelta(hours=1),
}


async def take_portfolio_snapshots(
    session: AsyncSession,
    quotes: QuoteSource,
    clock: Clock,
) -> int:
    """Tüm hesapların güncel portföy değerini (equity) hesaplayıp portfolio_snapshots'a yazar.

    Hesap nakitleri ve açık pozisyonlar tek SQL SELECT sorgusuyla tutarlı anlık görüntüden okunur.
    Açık pozisyonlardan herhangi biri için taze fiyat yoksa (`QuoteStale`) o hesabın kaydı atlanır.
    Yazılan kayıt sayısını döner.
    """
    now = clock.now()
    stmt = (
        select(
            Account.id.label("account_id"),
            Account.cash,
            Position.symbol,
            Position.quantity,
            Position.cost_basis,
        )
        .outerjoin(
            Position,
            and_(Position.account_id == Account.id, Position.quantity > 0),
        )
        .order_by(Account.id, Position.symbol)
    )
    rows = (await session.execute(stmt)).all()
    if not rows:
        return 0

    cash_by_account: dict[uuid.UUID, Decimal] = {}
    positions_by_account: dict[uuid.UUID, list[PositionInput]] = defaultdict(list)
    for row in rows:
        cash_by_account[row.account_id] = row.cash
        if row.symbol is not None:
            positions_by_account[row.account_id].append(
                PositionInput(
                    symbol=row.symbol,
                    quantity=row.quantity,
                    cost_basis=row.cost_basis,
                )
            )

    written = 0
    for account_id, cash in cash_by_account.items():
        acct_positions = positions_by_account.get(account_id, [])
        if not acct_positions:
            equity = q8(cash)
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
                    account_id,
                )
                continue
            valuation = value_portfolio(
                cash=cash,
                realized_pnl=Decimal("0"),
                positions=acct_positions,
                bids=bids,
                valued_at=now,
            )
            equity = valuation.equity

        session.add(PortfolioSnapshot(account_id=account_id, equity=equity, taken_at=now))
        written += 1

    if written > 0:
        await session.commit()
    return written


async def run_snapshot_loop(
    quotes_factory: Callable[[], QuoteSource] = get_quote_source,
    clock_factory: Callable[[], Clock] = SystemClock,
    session_factory=SessionLocal,
    interval_seconds: float = DEFAULT_SNAPSHOT_INTERVAL_SECONDS,
    sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Her `interval_seconds` (varsayılan 60 sn) aralıkla portföy anlık görüntüsü kaydeder."""
    logger.info("Portföy anlık görüntü zamanlayıcısı başladı (aralık: %.1fs).", interval_seconds)
    try:
        while True:
            await sleep_fn(interval_seconds)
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
                logger.warning(
                    "Portföy anlık görüntüsü alınırken hata: %r", exc, exc_info=True
                )
    except asyncio.CancelledError:
        logger.info("Portföy anlık görüntü zamanlayıcısı durduruldu.")
        raise


async def get_portfolio_history(
    session: AsyncSession,
    user_id: uuid.UUID,
    range_key: HistoryRange,
    clock: Clock,
) -> list[PortfolioHistoryPoint]:
    """Kullanıcının belirtilen zaman aralığındaki portföy değeri geçmişini artan sırada döner.

    Yalnızca `(taken_at, equity)` sütunları seçilir; `7d` (10 dk) ve `30d` (1 saat) için
    PostgreSQL `date_bin` + `DISTINCT ON` ile her aralıktan en güncel nokta döndürülür.
    """
    account_id = (
        await session.execute(select(Account.id).where(Account.user_id == user_id))
    ).scalar_one()

    since = clock.now() - RANGE_DELTAS[range_key]
    bucket_interval = BUCKET_INTERVALS[range_key]

    if bucket_interval is None:
        stmt = (
            select(PortfolioSnapshot.taken_at, PortfolioSnapshot.equity)
            .where(
                PortfolioSnapshot.account_id == account_id,
                PortfolioSnapshot.taken_at >= since,
            )
            .order_by(PortfolioSnapshot.taken_at.asc())
        )
    else:
        bucket = func.date_bin(bucket_interval, PortfolioSnapshot.taken_at, _BIN_ORIGIN)
        ranked = (
            select(
                PortfolioSnapshot.taken_at.label("taken_at"),
                PortfolioSnapshot.equity.label("equity"),
                func.row_number()
                .over(partition_by=bucket, order_by=PortfolioSnapshot.taken_at.desc())
                .label("rn"),
            )
            .where(
                PortfolioSnapshot.account_id == account_id,
                PortfolioSnapshot.taken_at >= since,
            )
            .subquery()
        )
        stmt = (
            select(ranked.c.taken_at, ranked.c.equity)
            .where(ranked.c.rn == 1)
            .order_by(ranked.c.taken_at.asc())
        )

    rows = (await session.execute(stmt)).all()
    return [
        PortfolioHistoryPoint(
            taken_at=iso_utc(row.taken_at),
            equity=fmt(row.equity),
        )
        for row in rows
    ]
