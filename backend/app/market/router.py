"""Piyasa router'ı (K3 · görev 3.4 & 3.10).

GET /markets → tüm sembollerin son fiyatları ve işlem durumu.
GET /markets/{symbol}/candles?limit=300 → sembolün 1 dakikalık mum geçmişi.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import get_session
from app.errors import AppError
from app.market.candles import (
    DEFAULT_CANDLE_LIMIT,
    MAX_CANDLE_LIMIT,
    CandleStore,
    get_candle_store,
)
from app.market.clock import Clock, SystemClock, iso_utc
from app.market.guard import QuoteGuard, get_quote_guard
from app.market.provider import QuoteStore, get_quote_store
from app.market.schemas import CandleItem, MarketItem
from app.models import Asset
from app.money import fmt

router = APIRouter(tags=["market"])


def get_clock() -> Clock:
    return SystemClock()


SettingsDep = Annotated[Settings, Depends(get_settings)]
StoreDep = Annotated[QuoteStore, Depends(get_quote_store)]
CandleStoreDep = Annotated[CandleStore, Depends(get_candle_store)]
ClockDep = Annotated[Clock, Depends(get_clock)]
QuoteGuardDep = Annotated[QuoteGuard, Depends(get_quote_guard)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.get("/markets", response_model=list[MarketItem])
async def get_markets(
    settings: SettingsDep,
    store: StoreDep,
    clock: ClockDep,
    quote_guard: QuoteGuardDep,
    session: SessionDep,
) -> list[MarketItem]:
    """Tüm sembollerin son fiyat, işlem durumu, borsa kuralları ve komisyon oranını döner."""
    guard = QuoteGuard(
        store=store,
        clock=clock,
        stale_seconds=settings.quote_stale_seconds,
        symbols=settings.symbol_list,
        provider=quote_guard.provider,
        source=settings.market_source,
    )
    asset_rows = (
        await session.execute(select(Asset).where(Asset.symbol.in_(settings.symbol_list)))
    ).scalars().all()
    assets_by_symbol = {asset.symbol: asset for asset in asset_rows}
    fee_rate_str = fmt(settings.fee_rate)

    items: list[MarketItem] = []
    for symbol in settings.symbol_list:
        asset = assets_by_symbol.get(symbol)
        step_size = fmt(asset.step_size) if asset is not None else None
        min_qty = fmt(asset.min_qty) if asset is not None else None
        min_notional = fmt(asset.min_notional) if asset is not None else None

        quote = store.get(symbol)
        if quote is None:
            items.append(
                MarketItem(
                    symbol=symbol,
                    bid=None,
                    ask=None,
                    spread=None,
                    received_at=None,
                    tradeable=False,
                    step_size=step_size,
                    min_qty=min_qty,
                    min_notional=min_notional,
                    fee_rate=fee_rate_str,
                )
            )
            continue

        spread = quote.ask - quote.bid
        items.append(
            MarketItem(
                symbol=symbol,
                bid=fmt(quote.bid),
                ask=fmt(quote.ask),
                spread=fmt(spread),
                received_at=iso_utc(quote.received_at),
                tradeable=guard.is_tradeable(symbol),
                step_size=step_size,
                min_qty=min_qty,
                min_notional=min_notional,
                fee_rate=fee_rate_str,
            )
        )
    return items


@router.get("/markets/{symbol}/candles", response_model=list[CandleItem])
async def get_market_candles(
    symbol: str,
    settings: SettingsDep,
    candle_store: CandleStoreDep,
    limit: Annotated[int, Query(ge=1, le=MAX_CANDLE_LIMIT)] = DEFAULT_CANDLE_LIMIT,
) -> list[CandleItem]:
    """Sembolün son 1m mumlarını open_time artan sırada döner."""
    sym = symbol.upper()
    if sym not in settings.symbol_list:
        raise AppError(404, "SYMBOL_NOT_FOUND", f"Desteklenmeyen sembol: {sym}")

    candles = candle_store.get_candles(sym, limit=limit)
    return [
        CandleItem(
            open_time=iso_utc(c.open_time),
            open=fmt(c.open),
            high=fmt(c.high),
            low=fmt(c.low),
            close=fmt(c.close),
        )
        for c in candles
    ]
