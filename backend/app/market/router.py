"""Piyasa router'ı (K3 · görev 3.4 & 3.10).

GET /markets → tüm sembollerin son fiyatları ve işlem durumu.
GET /markets/{symbol}/candles?limit=300 → sembolün 1 dakikalık mum geçmişi.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.config import Settings, get_settings
from app.errors import AppError
from app.market.candles import (
    DEFAULT_CANDLE_LIMIT,
    MAX_CANDLE_LIMIT,
    CandleStore,
    get_candle_store,
)
from app.market.clock import Clock, SystemClock, iso_utc
from app.market.guard import QuoteGuard
from app.market.provider import QuoteStore, get_quote_store
from app.market.schemas import CandleItem, MarketItem
from app.money import fmt

router = APIRouter(tags=["market"])


def get_clock() -> Clock:
    return SystemClock()


SettingsDep = Annotated[Settings, Depends(get_settings)]
StoreDep = Annotated[QuoteStore, Depends(get_quote_store)]
CandleStoreDep = Annotated[CandleStore, Depends(get_candle_store)]
ClockDep = Annotated[Clock, Depends(get_clock)]


@router.get("/markets", response_model=list[MarketItem])
async def get_markets(
    settings: SettingsDep,
    store: StoreDep,
    clock: ClockDep,
) -> list[MarketItem]:
    """Tüm sembollerin son fiyat ve durumunu döner."""
    guard = QuoteGuard(
        store=store,
        clock=clock,
        stale_seconds=settings.quote_stale_seconds,
        symbols=settings.symbol_list,
    )
    items: list[MarketItem] = []
    for symbol in settings.symbol_list:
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
