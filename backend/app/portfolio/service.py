"""Portföy değerleme ve K/Z hesaplama servisi (K3 · görev 3.7).

Kurallar (CLAUDE.md ve Ekip Rehberi):
- Tüm yuvarlama işlemleri app/money.py (q8, mul, ratio_of, fmt) üzerinden yapılır.
- Asla float kullanılmaz; tüm değerler Decimal ile hesaplanır.
- Ağırlıklı ortalama maliyet (cost_basis) ve gerçekleşmiş K/Z (realized_pnl) K1'in
  emir transaction'ında yazılır.
- Gerçekleşmemiş K/Z = eldeki miktar × bid − kalan maliyet (cost_basis).
- Toplam portföy (equity) = nakit + Σ(eldeki miktar × bid).
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.exc import NoResultFound
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError
from app.market.clock import Clock, iso_utc
from app.market.provider import QuoteStore
from app.models import Account, CashEntry, Position, Trade
from app.money import fmt, mul, q8, ratio_of
from app.orders.quotes import QuoteSource, QuoteStale
from app.portfolio.schemas import PortfolioOut, PositionOut


@dataclass(frozen=True)
class PositionInput:
    symbol: str
    quantity: Decimal
    cost_basis: Decimal


@dataclass(frozen=True)
class ValuedPosition:
    symbol: str
    quantity: Decimal
    avg_cost: Decimal
    market_value: Decimal
    unrealized_pnl: Decimal


@dataclass(frozen=True)
class PortfolioValuation:
    cash: Decimal
    equity: Decimal
    realized_pnl: Decimal
    unrealized_pnl: Decimal
    valued_at: datetime
    positions: list[ValuedPosition]
    net_deposits: Decimal = Decimal("0")
    stale: bool = False


def value_position(
    symbol: str,
    quantity: Decimal,
    cost_basis: Decimal,
    bid: Decimal,
) -> ValuedPosition:
    """Tek bir pozisyonun birim ortalama maliyetini, piyasa değerini ve gerçekleşmemiş K/Z'sini
    hesaplar (saf fonksiyon)."""
    qty = q8(quantity)
    cost = q8(cost_basis)
    avg_cost = ratio_of(cost, Decimal("1"), qty) if qty > 0 else q8(Decimal("0"))
    market_value = mul(qty, bid)
    unrealized_pnl = q8(market_value - cost)
    return ValuedPosition(
        symbol=symbol,
        quantity=qty,
        avg_cost=avg_cost,
        market_value=market_value,
        unrealized_pnl=unrealized_pnl,
    )


def value_portfolio(
    cash: Decimal,
    realized_pnl: Decimal,
    positions: Sequence[PositionInput],
    bids: Mapping[str, Decimal],
    valued_at: datetime,
    net_deposits: Decimal = Decimal("0"),
    stale: bool = False,
) -> PortfolioValuation:
    """Nakit, gerçekleşmiş K/Z, açık pozisyonlar ve bid fiyatlarından portföy özetini hesaplar."""
    valued_positions: list[ValuedPosition] = []
    for pos in positions:
        if pos.quantity <= 0:
            continue
        if pos.symbol not in bids:
            raise AppError(
                409,
                "QUOTE_STALE",
                f"{pos.symbol} için canlı fiyat alınamıyor, portföy değerlenemiyor.",
            )
        valued_positions.append(
            value_position(pos.symbol, pos.quantity, pos.cost_basis, bids[pos.symbol])
        )

    total_market_value = sum((vp.market_value for vp in valued_positions), Decimal("0"))
    total_unrealized = q8(sum((vp.unrealized_pnl for vp in valued_positions), Decimal("0")))
    equity = q8(q8(cash) + total_market_value)

    return PortfolioValuation(
        cash=q8(cash),
        equity=equity,
        realized_pnl=q8(realized_pnl),
        unrealized_pnl=total_unrealized,
        valued_at=valued_at,
        positions=valued_positions,
        net_deposits=q8(net_deposits),
        stale=stale,
    )


def to_portfolio_out(v: PortfolioValuation) -> PortfolioOut:
    """Hesaplanan Decimal portföy verisini API sözleşmesindeki 8 ondalıklı string şemaya çevirir."""
    return PortfolioOut(
        cash=fmt(v.cash),
        equity=fmt(v.equity),
        realized_pnl=fmt(v.realized_pnl),
        unrealized_pnl=fmt(v.unrealized_pnl),
        valued_at=iso_utc(v.valued_at),
        positions=[
            PositionOut(
                symbol=vp.symbol,
                quantity=fmt(vp.quantity),
                avg_cost=fmt(vp.avg_cost),
                market_value=fmt(vp.market_value),
                unrealized_pnl=fmt(vp.unrealized_pnl),
            )
            for vp in v.positions
        ],
        net_deposits=fmt(v.net_deposits),
        stale=v.stale,
    )


def _resolve_bid(symbol: str, store: QuoteStore, quotes: QuoteSource) -> tuple[Decimal, bool]:
    """Pozisyon değerlemesi için sembolün (bid, is_stale) çiftini döner; fiyat yoksa 409."""
    try:
        return quotes.get_tradeable_quote(symbol).bid, False
    except QuoteStale:
        stored = store.get(symbol)
        if stored is not None:
            return stored.bid, True
        raise AppError(
            409,
            "QUOTE_STALE",
            f"{symbol} için canlı fiyat alınamıyor, portföy değerlenemiyor.",
        ) from None


async def build_portfolio(
    session: AsyncSession,
    user_id: uuid.UUID,
    store: QuoteStore,
    quotes: QuoteSource,
    clock: Clock,
) -> PortfolioOut:
    """Kullanıcının nakit, gerçekleşmiş K/Z ve açık pozisyonlarını TEK SQL sorgusunda
    (READ COMMITTED altında dahi tek tutarlı anlık görüntüden) okuyup bid fiyatlarıyla değerler."""
    acct_cte = (
        select(Account.id.label("account_id"), Account.cash.label("cash"))
        .where(Account.user_id == user_id)
        .cte("acct")
    )
    realized_cte = (
        select(
            Trade.account_id.label("account_id"),
            func.sum(Trade.realized_pnl).label("realized_total"),
        )
        .where(Trade.account_id.in_(select(acct_cte.c.account_id)))
        .group_by(Trade.account_id)
        .cte("realized")
    )
    net_deposits_cte = (
        select(
            CashEntry.account_id.label("account_id"),
            func.sum(CashEntry.amount).label("net_deposits"),
        )
        .where(
            CashEntry.account_id.in_(select(acct_cte.c.account_id)),
            CashEntry.kind.in_(("INITIAL", "DEPOSIT", "WITHDRAW")),
        )
        .group_by(CashEntry.account_id)
        .cte("net_dep")
    )
    stmt = (
        select(
            acct_cte.c.cash,
            func.coalesce(realized_cte.c.realized_total, Decimal("0")).label("realized_total"),
            func.coalesce(net_deposits_cte.c.net_deposits, Decimal("0")).label("net_deposits"),
            Position.symbol,
            Position.quantity,
            Position.cost_basis,
        )
        .select_from(acct_cte)
        .outerjoin(realized_cte, realized_cte.c.account_id == acct_cte.c.account_id)
        .outerjoin(net_deposits_cte, net_deposits_cte.c.account_id == acct_cte.c.account_id)
        .outerjoin(
            Position,
            and_(Position.account_id == acct_cte.c.account_id, Position.quantity > 0),
        )
        .order_by(Position.symbol)
    )
    rows = (await session.execute(stmt)).all()
    if not rows:
        raise NoResultFound(f"user_id={user_id} için hesap bulunamadı.")

    cash = rows[0].cash
    realized_total = Decimal(str(rows[0].realized_total))
    net_deposits = Decimal(str(rows[0].net_deposits))
    inputs = [
        PositionInput(symbol=row.symbol, quantity=row.quantity, cost_basis=row.cost_basis)
        for row in rows
        if row.symbol is not None
    ]
    bids: dict[str, Decimal] = {}
    any_stale = False
    for inp in inputs:
        bid, is_stale = _resolve_bid(inp.symbol, store, quotes)
        bids[inp.symbol] = bid
        if is_stale:
            any_stale = True

    valuation = value_portfolio(
        cash=cash,
        realized_pnl=realized_total,
        positions=inputs,
        bids=bids,
        valued_at=clock.now(),
        net_deposits=net_deposits,
        stale=any_stale,
    )
    return to_portfolio_out(valuation)
