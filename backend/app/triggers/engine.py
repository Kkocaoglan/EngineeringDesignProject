"""Fiyat alarmı ve limit/stop-zarar emir tetikleyici motoru (K3 · Issue #126).

Kurallar (docs/api.md · #122 ve #126):
- Lifespan'da başlar, saniyede bir (SSE ile aynı aralık) çalışır; kapanışta temizce iptal edilir.
- Her sembol için QuoteSource.get_tradeable_quote(symbol) taze değilse (QuoteStale) o sembol
  tamamen atlanır — bayat fiyatla asla alarm veya emir tetiklenmez.
- Fiyat alarmları: ABOVE (bid >= price), BELOW (bid <= price). Yalnızca bir kez tetiklenir:
  SELECT ... FOR UPDATE ile ACTIVE -> TRIGGERED, triggered_at, triggered_price (bid) yazılır
  ve commit sonrası yalnızca sahibine SSE `alert_triggered` gönderilir.
- Açık LIMIT/STOP emirler:
    LIMIT BUY  -> ask <= limit_price
    LIMIT SELL -> bid >= limit_price
    STOP SELL  -> bid <= stop_price
  Koşul tutunca `fill_open_order(session, order_id, quotes)` çağrılır; FILLED/REJECTED dönünce
  yalnızca sahibine SSE `order_updated` gönderilir.
- Bir alarmda ya da emirde hata olursa loglanır ve diğerlerine devam edilir; arka plan görevi
  asla ölmez.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.service import to_alert_out
from app.config import get_settings
from app.db import SessionLocal
from app.market.clock import Clock, SystemClock
from app.models import Account, Order, PriceAlert
from app.money import q8
from app.orders.quotes import Quote, QuoteSource, QuoteStale, get_quote_source
from app.stream.broadcaster import notify_alert_triggered, notify_order_updated

logger = logging.getLogger(__name__)

DEFAULT_TRIGGER_INTERVAL_SECONDS = 1.0

FillOrderFn = Callable[
    [AsyncSession, uuid.UUID, QuoteSource],
    Awaitable[dict[str, Any] | None],
]

_warned_missing_fill = False


async def _default_fill_open_order(
    session: AsyncSession,
    order_id: uuid.UUID,
    quotes: QuoteSource,
) -> dict[str, Any] | None:
    """#125 (fill_open_order) main'e girdiğinde otomatik bağlanır; henüz yoksa None döner."""
    global _warned_missing_fill
    from app.orders import service as orders_service

    fn = getattr(orders_service, "fill_open_order", None)
    if fn is None:
        if not _warned_missing_fill:
            logger.warning("fill_open_order henüz tanımlı değil (#125 bekleniyor); emir atlandı.")
            _warned_missing_fill = True
        return None
    return await fn(session, order_id, quotes)


def alert_triggered_by_quote(direction: str, target_price: Decimal, quote: Quote) -> bool:
    """Fiyat alarmı tetiklenme koşulu (yalnızca bid üzerinden, Decimal karşılaştırma)."""
    if direction == "ABOVE":
        return quote.bid >= target_price
    if direction == "BELOW":
        return quote.bid <= target_price
    return False


def order_triggered_by_quote(
    order_type: str,
    side: str,
    limit_price: Decimal | None,
    stop_price: Decimal | None,
    quote: Quote,
) -> bool:
    """LIMIT/STOP emir tetiklenme koşulu (#122 kural tablosu)."""
    if order_type == "LIMIT" and side == "BUY":
        return limit_price is not None and quote.ask <= limit_price
    if order_type == "LIMIT" and side == "SELL":
        return limit_price is not None and quote.bid >= limit_price
    if order_type == "STOP" and side == "SELL":
        return stop_price is not None and quote.bid <= stop_price
    return False


async def _trigger_single_alert(
    session_factory: Callable[[], AsyncSession],
    alert_id: uuid.UUID,
    user_id: uuid.UUID,
    quote: Quote,
    clock: Clock,
    on_alert_triggered: Callable[[uuid.UUID, dict[str, Any]], None],
) -> bool:
    """Tek bir alarmı atomik olarak ACTIVE -> TRIGGERED yapar; başka turda tekrar tetiklenmez."""
    payload: dict[str, Any] | None = None
    async with session_factory() as session:
        async with session.begin():
            alert = (
                await session.execute(
                    select(PriceAlert)
                    .where(PriceAlert.id == alert_id, PriceAlert.status == "ACTIVE")
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if alert is None:
                return False
            if not alert_triggered_by_quote(alert.direction, alert.price, quote):
                return False
            alert.status = "TRIGGERED"
            alert.triggered_at = clock.now()
            alert.triggered_price = q8(quote.bid)
            await session.flush()
            payload = to_alert_out(alert).model_dump()

    if payload is not None:
        on_alert_triggered(user_id, payload)
        return True
    return False


async def process_triggers_once(
    *,
    session_factory: Callable[[], AsyncSession] = SessionLocal,
    quotes: QuoteSource | None = None,
    clock: Clock | None = None,
    symbols: Sequence[str] | None = None,
    fill_order_fn: FillOrderFn | None = None,
    on_alert_triggered: Callable[[uuid.UUID, dict[str, Any]], None] = notify_alert_triggered,
    on_order_updated: Callable[[uuid.UUID, dict[str, Any]], None] = notify_order_updated,
) -> tuple[int, int]:
    """Tek bir tetikleme turu çalıştırır.

    Dönen demet: `(tetiklenen_alarm_sayisi, guncellenen_emir_sayisi)`.
    """
    quote_source = quotes if quotes is not None else get_quote_source()
    active_clock = clock if clock is not None else SystemClock()
    target_symbols = [
        s.upper() for s in (symbols if symbols is not None else get_settings().symbol_list)
    ]
    fill_fn = fill_order_fn if fill_order_fn is not None else _default_fill_open_order

    # 1. Yalnızca taze ve işleme açık sembolleri topla; bayat semboller tamamen atlanır.
    fresh_quotes: dict[str, Quote] = {}
    for sym in target_symbols:
        try:
            fresh_quotes[sym] = quote_source.get_tradeable_quote(sym)
        except QuoteStale:
            continue

    if not fresh_quotes:
        return 0, 0

    fresh_symbols = list(fresh_quotes.keys())

    # 2. Aday ACTIVE alarmları ve OPEN LIMIT/STOP emirleri oku.
    async with session_factory() as read_session:
        alert_candidates = (
            await read_session.execute(
                select(
                    PriceAlert.id,
                    Account.user_id,
                    PriceAlert.symbol,
                    PriceAlert.direction,
                    PriceAlert.price,
                )
                .join(Account, Account.id == PriceAlert.account_id)
                .where(
                    PriceAlert.status == "ACTIVE",
                    PriceAlert.symbol.in_(fresh_symbols),
                )
            )
        ).all()

        order_candidates = (
            await read_session.execute(
                select(
                    Order.id,
                    Account.user_id,
                    Order.symbol,
                    Order.order_type,
                    Order.side,
                    Order.limit_price,
                    Order.stop_price,
                )
                .join(Account, Account.id == Order.account_id)
                .where(
                    Order.status == "OPEN",
                    Order.order_type.in_(("LIMIT", "STOP")),
                    Order.symbol.in_(fresh_symbols),
                )
                .order_by(Order.created_at.asc(), Order.id.asc())
            )
        ).all()

    # 3. Alarmları işle (her alarm yalıtılmış — biri hata verse diğerleri devam eder).
    triggered_alerts = 0
    for alert_id, user_id, sym, direction, target_price in alert_candidates:
        quote = fresh_quotes[sym]
        if not alert_triggered_by_quote(direction, target_price, quote):
            continue
        try:
            fired = await _trigger_single_alert(
                session_factory=session_factory,
                alert_id=alert_id,
                user_id=user_id,
                quote=quote,
                clock=active_clock,
                on_alert_triggered=on_alert_triggered,
            )
            if fired:
                triggered_alerts += 1
        except Exception:
            logger.exception("Fiyat alarmı işlenirken hata (alert_id=%s)", alert_id)

    # 4. Açık LIMIT/STOP emirleri işle (bir emirde hata olursa logla, diğerlerine devam et).
    updated_orders = 0
    for order_id, user_id, sym, order_type, side, limit_price, stop_price in order_candidates:
        quote = fresh_quotes[sym]
        if not order_triggered_by_quote(order_type, side, limit_price, stop_price, quote):
            continue
        try:
            async with session_factory() as order_session:
                updated = await fill_fn(order_session, order_id, quote_source)
            if updated is not None:
                updated_orders += 1
                on_order_updated(user_id, updated)
        except Exception:
            logger.exception("Açık emir tetiklenirken hata (order_id=%s)", order_id)

    return triggered_alerts, updated_orders


async def run_trigger_loop(
    *,
    interval_seconds: float = DEFAULT_TRIGGER_INTERVAL_SECONDS,
    session_factory: Callable[[], AsyncSession] = SessionLocal,
    quotes: QuoteSource | None = None,
    clock: Clock | None = None,
    symbols: Sequence[str] | None = None,
    fill_order_fn: FillOrderFn | None = None,
) -> None:
    """Arka planda saniyede bir tetikleme turu çalıştırır; hata olsa da görev ölmez."""
    while True:
        try:
            await process_triggers_once(
                session_factory=session_factory,
                quotes=quotes,
                clock=clock,
                symbols=symbols,
                fill_order_fn=fill_order_fn,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Tetikleyici döngü turunda beklenmeyen hata; devam ediliyor")
        await asyncio.sleep(interval_seconds)
