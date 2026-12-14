"""Portföy router'ı (K3 · görev 3.7 & 3.11).

GET /portfolio → nakit, toplam portföy değeri (equity), gerçekleşmiş/gerçekleşmemiş K/Z ve
açık pozisyonların değerlemesi.
GET /portfolio/history?range=1d → portföy değeri (equity) zaman serisi.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import current_user
from app.db import get_session
from app.market.clock import Clock, SystemClock
from app.market.provider import QuoteStore, get_quote_store
from app.models import User
from app.orders.quotes import QuoteSource, get_quote_source
from app.portfolio.schemas import PortfolioHistoryPoint, PortfolioOut
from app.portfolio.service import build_portfolio
from app.portfolio.snapshots import HistoryRange, get_portfolio_history

router = APIRouter(tags=["portfolio"])


def get_portfolio_clock() -> Clock:
    return SystemClock()


UserDep = Annotated[User, Depends(current_user)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
StoreDep = Annotated[QuoteStore, Depends(get_quote_store)]
QuotesDep = Annotated[QuoteSource, Depends(get_quote_source)]
ClockDep = Annotated[Clock, Depends(get_portfolio_clock)]


@router.get("/portfolio", response_model=PortfolioOut)
async def get_portfolio(
    user: UserDep,
    session: SessionDep,
    store: StoreDep,
    quotes: QuotesDep,
    clock: ClockDep,
) -> PortfolioOut:
    """Giriş yapmış kullanıcının güncel portföy değerlemesini ve K/Z durumunu döner."""
    return await build_portfolio(
        session=session,
        user_id=user.id,
        store=store,
        quotes=quotes,
        clock=clock,
    )


@router.get("/portfolio/history", response_model=list[PortfolioHistoryPoint])
async def portfolio_history(
    user: UserDep,
    session: SessionDep,
    clock: ClockDep,
    time_range: Annotated[HistoryRange, Query(alias="range")] = "1d",
) -> list[PortfolioHistoryPoint]:
    """Giriş yapmış kullanıcının seçilen aralıktaki portföy değeri geçmişini döner."""
    return await get_portfolio_history(
        session=session,
        user_id=user.id,
        range_key=time_range,
        clock=clock,
    )
