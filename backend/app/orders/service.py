"""execute_order ve limit/stop emir motoru (K1 · görev 1.7 / #125).

Adımlar (hepsi TEK transaction içinde):
  1. Hesap satırını kilitle (SELECT ... FOR UPDATE). Aynı hesaba gelen ikinci istek bekler.
  2. Aynı Idempotency-Key ile emir var mı? Varsa: içerik aynıysa eski cevabı aynen döndür,
     farklıysa 422 IDEMPOTENCY_KEY_REUSED.
  3. MARKET: sembol ve borsa kuralları → fiyat (taze değilse 409 QUOTE_STALE) → fiyat oynaması →
     filtreler, derinlik, bakiye/pozisyon kontrolleri → orders + trades + cash_entries + positions.
     LIMIT/STOP: fiyat okumadan filtre, açık emir sınırı (20), available_cash / açık satış
     kontrolleri → orders'a OPEN kaydı (trades ve cash_entries yazılmaz).
  4. fill_open_order: hesap kilidi + emir FOR UPDATE → hâlâ OPEN ve tetik koşulu taze fiyatla
     sağlanıyorsa MARKET ile aynı _commit_fill yolundan geçir; para/coin yetmezse REJECTED.
  5. Commit. Arada beklenmeyen hata olursa rollback: hiçbir tabloya satır yazılmaz.
"""

import hashlib
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.service import available_cash
from app.config import get_settings
from app.errors import AppError
from app.models import Account, Asset, CashEntry, Order, Position, Trade
from app.money import floor_to_step, fmt, mul, q8, quantity_for_quote
from app.orders.quotes import Quote, QuoteSource, QuoteStale
from app.orders.rules import (
    AssetRules,
    Fill,
    PositionAfter,
    Side,
    apply_fill,
    check_funds,
    check_price_moved,
    price_fill,
    request_hash,
)
from app.stream.broadcaster import notify_order_updated, notify_portfolio_updated

OrderType = Literal["MARKET", "LIMIT", "STOP"]
MAX_OPEN_ORDERS = 20
OpenOrderErrorAction = Literal["RETRY", "REJECT"]

# Açık LIMIT/STOP emir tetiklenirken oluşan AppError kodları için tek karar tablosu (#174):
# - "RETRY": geçici piyasa/derinlik koşulu; emir OPEN kalır, sonraki tikte yeniden denenir.
# - "REJECT": kalıcı hesap veya kural ihlali; emir REJECTED + reject_reason ile kapatılır.
OPEN_ORDER_FILL_ERROR_POLICY: dict[str, OpenOrderErrorAction] = {
    "DEPTH_EXCEEDED": "RETRY",
    "QUOTE_STALE": "RETRY",
    "PRICE_MOVED": "RETRY",
    "INSUFFICIENT_FUNDS": "REJECT",
    "INSUFFICIENT_POSITION": "REJECT",
    "FILTER_VIOLATION": "REJECT",
}


@dataclass(frozen=True)
class OrderRequest:
    idempotency_key: uuid.UUID
    symbol: str
    side: Side
    quantity: Decimal | None = None
    expected_price: Decimal | None = None
    order_type: OrderType = "MARKET"
    limit_price: Decimal | None = None
    stop_price: Decimal | None = None
    quote_amount: Decimal | None = None


decision_log = logging.getLogger("app.orders.decision")


@dataclass
class _Decision:
    """Emir karar logu için toplanan bilgiler (Ek Rehber v1.1, Bölüm 3.2).
    Bir kullanıcı "param gitti" derse ilk bakılacak yer bu satırlardır."""

    account_id: uuid.UUID | None = None
    price: Decimal | None = None
    quote_age_ms: int | None = None
    extra: dict[str, str] = field(default_factory=dict)


def _log_decision(req: OrderRequest, d: _Decision, result: str) -> None:
    qty = fmt(req.quantity) if req.quantity is not None else "-"
    quote_amount = fmt(req.quote_amount) if req.quote_amount is not None else "-"
    decision_log.info(
        "order_decision account=%s key=%s symbol=%s side=%s qty=%s quote_amount=%s result=%s "
        "price=%s quote_age_ms=%s",
        d.account_id, req.idempotency_key, req.symbol, req.side, qty, quote_amount, result,
        fmt(d.price) if d.price is not None else "-",
        d.quote_age_ms if d.quote_age_ms is not None else "-",
    )


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _order_request_hash(req: OrderRequest) -> str:
    if req.order_type == "MARKET":
        return request_hash(req.symbol, req.side, req.quantity, req.expected_price,
                            req.quote_amount)
    ep = fmt(req.expected_price) if req.expected_price is not None else "-"
    lp = fmt(req.limit_price) if req.limit_price is not None else "-"
    sp = fmt(req.stop_price) if req.stop_price is not None else "-"
    qty = fmt(req.quantity) if req.quantity is not None else "-"
    raw = f"{req.order_type}|{req.symbol}|{req.side}|{qty}|{ep}|{lp}|{sp}"
    if req.quote_amount is not None:
        raw += f"|Q:{fmt(req.quote_amount)}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _validate_order_request(req: OrderRequest) -> None:
    if req.quantity is not None and req.quote_amount is not None:
        raise AppError(422, "VALIDATION_ERROR",
                       "quantity ve quote_amount aynı anda gönderilemez.")
    if req.quantity is None and req.quote_amount is None:
        raise AppError(422, "VALIDATION_ERROR",
                       "quantity veya quote_amount alanlarından biri zorunlu.")
    if req.quote_amount is not None:
        if req.order_type != "MARKET" or req.side != "BUY":
            raise AppError(422, "VALIDATION_ERROR",
                           "quote_amount yalnızca MARKET BUY emirlerinde kullanılabilir.")
        if req.quote_amount <= 0:
            raise AppError(422, "VALIDATION_ERROR",
                           "quote_amount 0'dan büyük olmalı.")
    if req.order_type == "MARKET":
        if req.limit_price is not None or req.stop_price is not None:
            raise AppError(422, "VALIDATION_ERROR",
                           "MARKET emirde limit_price veya stop_price gönderilemez.")
        return
    if req.order_type == "LIMIT":
        if req.limit_price is None or req.limit_price <= 0:
            raise AppError(422, "VALIDATION_ERROR",
                           "LIMIT emirde limit_price 0'dan büyük olmalı.")
        if req.stop_price is not None:
            raise AppError(422, "VALIDATION_ERROR", "LIMIT emirde stop_price gönderilemez.")
        return
    if req.order_type == "STOP":
        if req.side != "SELL":
            raise AppError(422, "VALIDATION_ERROR", "STOP emir yalnızca SELL olabilir.")
        if req.stop_price is None or req.stop_price <= 0:
            raise AppError(422, "VALIDATION_ERROR", "STOP emirde stop_price 0'dan büyük olmalı.")
        if req.limit_price is not None:
            raise AppError(422, "VALIDATION_ERROR", "STOP emirde limit_price gönderilemez.")
        return
    raise AppError(422, "VALIDATION_ERROR", f"Geçersiz emir türü: {req.order_type}.")


async def execute_order(session: AsyncSession, user_id: uuid.UUID, req: OrderRequest,
                        quotes: QuoteSource) -> dict[str, Any]:
    """Emri işler ve 201 cevabının gövdesini döndürür. Reddedilirse AppError fırlatır.
    Her çağrı için tek satırlık bir karar kaydı yazılır (FILLED, OPEN, REPLAYED ya da red kodu)."""
    decision = _Decision()
    try:
        _validate_order_request(req)
        response = await _execute(session, user_id, req, quotes, decision)
    except AppError as exc:
        _log_decision(req, decision, exc.code)
        raise
    result = decision.extra.get("result", "FILLED")
    _log_decision(req, decision, result)
    if result == "FILLED":
        notify_portfolio_updated(user_id)
    return response


async def _execute(session: AsyncSession, user_id: uuid.UUID, req: OrderRequest,
                   quotes: QuoteSource, decision: _Decision) -> dict[str, Any]:
    req_hash = _order_request_hash(req)
    if session.in_transaction():
        # Aynı istekte kullanıcıyı bulan okuma (current_user) örtük bir transaction açtı;
        # yazma yok, kapatıp emri kendi temiz transaction'ında işliyoruz.
        await session.commit()
    try:
        async with session.begin():
            account = (await session.execute(
                select(Account).where(Account.user_id == user_id).with_for_update()
            )).scalar_one()
            decision.account_id = account.id
            existing = await _find_order(session, account.id, req.idempotency_key)
            if existing is not None:
                decision.extra["result"] = "REPLAYED"
                return _replay(existing, req_hash)
            if req.order_type == "MARKET":
                return await _fill_order(session, account, req, req_hash, quotes, decision)
            decision.extra["result"] = "OPEN"
            return await _place_open_order(session, account, req, req_hash, decision)
    except IntegrityError:
        # Kilitten kaçan nadir bir yarış: UNIQUE(account_id, idempotency_key) ikinci kaydı
        # reddetti. Transaction geri alındı; ilk isteğin sonucunu döndürürüz.
        async with session.begin():
            account_id = (await session.execute(
                select(Account.id).where(Account.user_id == user_id)
            )).scalar_one()
            existing = await _find_order(session, account_id, req.idempotency_key)
        if existing is None:
            raise
        decision.extra["result"] = "REPLAYED"
        return _replay(existing, req_hash)


async def _find_order(session: AsyncSession, account_id: uuid.UUID,
                      key: uuid.UUID) -> Order | None:
    return (await session.execute(
        select(Order).where(Order.account_id == account_id, Order.idempotency_key == key)
    )).scalar_one_or_none()


def _replay(order: Order, req_hash: str) -> dict[str, Any]:
    if order.request_hash != req_hash:
        raise AppError(422, "IDEMPOTENCY_KEY_REUSED",
                       "Bu Idempotency-Key farklı içerikli bir emir için kullanılmış.")
    return order.response


async def _load_rules(session: AsyncSession, symbol: str) -> AssetRules:
    if symbol not in get_settings().symbol_list:
        raise AppError(422, "FILTER_VIOLATION", f"{symbol} desteklenen semboller arasında değil.")
    asset = await session.get(Asset, symbol)
    if asset is None:
        # Borsa kuralları (K3) henüz yüklenmediyse sistem açık ama emirler kapalı.
        raise AppError(422, "FILTER_VIOLATION", f"{symbol} için borsa kuralları yüklenmedi.")
    return AssetRules(asset.step_size, asset.min_qty, asset.min_notional)


async def _reserved_sell_quantity(
    session: AsyncSession,
    account_id: uuid.UUID,
    symbol: str,
) -> Decimal:
    return (await session.execute(
        select(func.coalesce(func.sum(Order.requested_quantity), Decimal("0"))).where(
            Order.account_id == account_id,
            Order.symbol == symbol,
            Order.side == "SELL",
            Order.status == "OPEN",
        )
    )).scalar_one()


async def _commit_fill(
    session: AsyncSession,
    account: Account,
    rules: AssetRules,
    quote: Quote,
    symbol: str,
    side: Side,
    requested_quantity: Decimal,
    order: Order | None = None,
    *,
    create_order_args: dict[str, Any] | None = None,
    spendable: Decimal | None = None,
    sellable: Decimal | None = None,
) -> tuple[Order, Trade, Fill]:
    """MARKET ve açık LIMIT/STOP emirleri için tek ortak gerçekleşme yolu.
    spendable: alımda harcanabilecek nakit (açık limit alımların ayırdığı para düşülmüş).
    sellable: satımda kullanılabilecek miktar (açık satış emirlerinin ayırdığı miktar düşülmüş)."""
    settings = get_settings()
    fill = price_fill(side, requested_quantity, quote, rules, settings.fee_rate)
    if fill.side == "BUY":
        check_funds(account.cash if spendable is None else spendable, fill)
    elif fill.side == "SELL" and sellable is not None and fill.quantity > sellable:
        raise AppError(
            422,
            "INSUFFICIENT_POSITION",
            f"Kullanılabilir {symbol} miktarı {fmt(sellable)}, "
            f"{fmt(fill.quantity)} satılamaz.",
        )

    position = (await session.execute(
        select(Position).where(Position.account_id == account.id, Position.symbol == symbol)
    )).scalar_one_or_none()
    held = position.quantity if position else Decimal("0")
    cost = position.cost_basis if position else Decimal("0")
    after = apply_fill(held, cost, fill)  # satışta INSUFFICIENT_POSITION burada

    if order is None:
        assert create_order_args is not None
        order = Order(**create_order_args, status="FILLED", response={})
        session.add(order)
        await session.flush()
    else:
        order.status = "FILLED"
        order.updated_at = datetime.now(UTC)

    trade = Trade(
        order_id=order.id, account_id=account.id, symbol=symbol, side=fill.side,
        quantity=fill.quantity, price=fill.price, notional=fill.notional, fee=fill.fee,
        fee_rate=fill.fee_rate, realized_pnl=after.realized_pnl, bid=quote.bid,
        ask=quote.ask, quote_received_at=quote.received_at,
        source=settings.market_source,
    )
    session.add(trade)
    await session.flush()

    session.add(CashEntry(account_id=account.id, amount=fill.cash_delta, kind=fill.side,
                          trade_id=trade.id))
    account.cash = q8(account.cash + fill.cash_delta)
    await _write_position(session, account.id, symbol, position, after)
    return order, trade, fill


async def _fill_order(session: AsyncSession, account: Account, req: OrderRequest,
                      req_hash: str, quotes: QuoteSource, decision: _Decision) -> dict[str, Any]:
    settings = get_settings()
    rules = await _load_rules(session, req.symbol)
    try:
        quote = quotes.get_tradeable_quote(req.symbol)
    except QuoteStale as exc:
        raise AppError(409, "QUOTE_STALE",
                       "Canlı fiyat alınamıyor, emirler geçici olarak kapalı.") from exc
    decision.price = quote.ask if req.side == "BUY" else quote.bid
    decision.quote_age_ms = int((datetime.now(UTC) - quote.received_at).total_seconds() * 1000)

    check_price_moved(req.side, quote, req.expected_price, settings.price_tolerance)
    # Açık limit alım emirlerinin ayırdığı para piyasa alımında harcanamaz.
    spendable = (await available_cash(session, account, settings.fee_rate)
                 if req.side == "BUY" else None)
    # Açık satış emirlerinin ayırdığı miktar piyasa satışında satılamaz.
    sellable: Decimal | None = None
    if req.side == "SELL":
        position = (await session.execute(
            select(Position).where(
                Position.account_id == account.id,
                Position.symbol == req.symbol,
            )
        )).scalar_one_or_none()
        held = position.quantity if position else Decimal("0")
        reserved_qty = await _reserved_sell_quantity(session, account.id, req.symbol)
        sellable = q8(held - reserved_qty)
    if req.quote_amount is not None:
        quantity = quantity_for_quote(
            req.quote_amount, quote.ask, settings.fee_rate, rules.step_size
        )
    else:
        assert req.quantity is not None
        quantity = req.quantity
    order, trade, fill = await _commit_fill(
        session, account, rules, quote, req.symbol, req.side, quantity,
        create_order_args={
            "account_id": account.id,
            "idempotency_key": req.idempotency_key,
            "request_hash": req_hash,
            "symbol": req.symbol,
            "side": req.side,
            "requested_quantity": quantity,
            "expected_price": req.expected_price,
        },
        spendable=spendable,
        sellable=sellable,
    )
    order.response = _response(order, trade, fill, account.cash, quote.received_at)
    await session.flush()
    return order.response


async def _place_open_order(session: AsyncSession, account: Account, req: OrderRequest,
                            req_hash: str, decision: _Decision) -> dict[str, Any]:
    settings = get_settings()
    rules = await _load_rules(session, req.symbol)
    trigger_price = req.limit_price if req.order_type == "LIMIT" else req.stop_price
    assert trigger_price is not None
    assert req.quantity is not None  # quote_amount yalnızca MARKET BUY'da geçerli
    decision.price = trigger_price

    qty = floor_to_step(req.quantity, rules.step_size)
    if qty <= 0 or qty < rules.min_qty:
        raise AppError(422, "FILTER_VIOLATION",
                       f"Miktar en az {fmt(max(rules.min_qty, rules.step_size))} olmalı "
                       f"(adım: {fmt(rules.step_size)}).")
    notional = mul(qty, trigger_price)
    if notional < rules.min_notional:
        raise AppError(422, "FILTER_VIOLATION",
                       f"İşlem tutarı en az {fmt(rules.min_notional)} USDT olmalı.")

    open_count = (await session.execute(
        select(func.count(Order.id)).where(
            Order.account_id == account.id,
            Order.status == "OPEN",
        )
    )).scalar_one()
    if open_count >= MAX_OPEN_ORDERS:
        raise AppError(422, "TOO_MANY_OPEN_ORDERS",
                       f"Hesap başına en fazla {MAX_OPEN_ORDERS} açık emir bulunabilir.")

    if req.side == "BUY":
        required = mul(notional, Decimal("1") + settings.fee_rate)
        avail = await available_cash(session, account, settings.fee_rate)
        if required > avail:
            raise AppError(422, "INSUFFICIENT_FUNDS",
                           f"Yetersiz kullanılabilir bakiye: gereken {fmt(required)}, "
                           f"mevcut {fmt(avail)}.")
    else:
        position = (await session.execute(
            select(Position).where(
                Position.account_id == account.id,
                Position.symbol == req.symbol,
            )
        )).scalar_one_or_none()
        held = position.quantity if position else Decimal("0")
        reserved_qty = await _reserved_sell_quantity(session, account.id, req.symbol)
        avail_qty = q8(held - reserved_qty)
        if qty > avail_qty:
            raise AppError(422, "INSUFFICIENT_POSITION",
                           f"Kullanılabilir {req.symbol} miktarı {fmt(avail_qty)}, "
                           f"{fmt(qty)} satılamaz.")

    now = datetime.now(UTC)
    order = Order(
        account_id=account.id,
        idempotency_key=req.idempotency_key,
        request_hash=req_hash,
        symbol=req.symbol,
        side=req.side,
        order_type=req.order_type,
        requested_quantity=qty,
        expected_price=req.expected_price,
        limit_price=req.limit_price,
        stop_price=req.stop_price,
        status="OPEN",
        response={},
        created_at=now,
        updated_at=now,
    )
    session.add(order)
    await session.flush()
    order.response = _open_order_response(order)
    await session.flush()
    return order.response


def _trigger_met(order: Order, quote: Quote) -> bool:
    if order.order_type == "LIMIT" and order.side == "BUY":
        return order.limit_price is not None and quote.ask <= order.limit_price
    if order.order_type == "LIMIT" and order.side == "SELL":
        return order.limit_price is not None and quote.bid >= order.limit_price
    if order.order_type == "STOP" and order.side == "SELL":
        return order.stop_price is not None and quote.bid <= order.stop_price
    return False


async def fill_open_order(session: AsyncSession, order_id: uuid.UUID,
                          quotes: QuoteSource) -> dict[str, Any] | None:
    """Açık LIMIT/STOP emri taze fiyatla gerçekleştirir (K3 tetikleyici çağırır).
    Hâlâ OPEN değilse, fiyat bayatsa, tetik koşulu sağlanmıyorsa veya geçici hata (ör.
    DEPTH_EXCEEDED) oluşursa OPEN kalır ve None döner; kalıcı hatada REJECTED işaretler."""
    if session.in_transaction():
        await session.commit()
    user_id: uuid.UUID | None = None
    result: dict[str, Any] | None = None
    async with session.begin():
        account_id = (await session.execute(
            select(Order.account_id).where(Order.id == order_id)
        )).scalar_one_or_none()
        if account_id is None:
            return None
        # Kilit sırası cancel_order ve execute_order ile aynı: önce Account, sonra Order.
        account = (await session.execute(
            select(Account).where(Account.id == account_id).with_for_update()
        )).scalar_one()
        user_id = account.user_id
        order = (await session.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )).scalar_one_or_none()
        if order is None or order.status != "OPEN":
            return None

        try:
            quote = quotes.get_tradeable_quote(order.symbol)
        except QuoteStale:
            return None
        if not _trigger_met(order, quote):
            return None

        decision = _Decision(
            account_id=account.id,
            price=quote.ask if order.side == "BUY" else quote.bid,
            quote_age_ms=int((datetime.now(UTC) - quote.received_at).total_seconds() * 1000),
        )
        side: Side = "BUY" if order.side == "BUY" else "SELL"
        order_type: OrderType = (
            "LIMIT" if order.order_type == "LIMIT"
            else "STOP" if order.order_type == "STOP"
            else "MARKET"
        )
        req_for_log = OrderRequest(
            idempotency_key=order.idempotency_key,
            symbol=order.symbol,
            side=side,
            quantity=order.requested_quantity,
            order_type=order_type,
            limit_price=order.limit_price,
            stop_price=order.stop_price,
        )
        try:
            rules = await _load_rules(session, order.symbol)
            spendable = None
            if side == "BUY" and order.limit_price is not None:
                fee_rate = get_settings().fee_rate
                own = mul(mul(order.requested_quantity, order.limit_price),
                          Decimal("1") + fee_rate)
                spendable = q8(await available_cash(session, account, fee_rate) + own)
            _, trade, _ = await _commit_fill(
                session, account, rules, quote, order.symbol, side,
                order.requested_quantity, order=order, spendable=spendable,
            )
            result = _order_item(order, trade.id)
            _log_decision(req_for_log, decision, "FILLED")
        except AppError as exc:
            if OPEN_ORDER_FILL_ERROR_POLICY.get(exc.code, "REJECT") == "RETRY":
                _log_decision(req_for_log, decision, f"DEFERRED:{exc.code}")
                return None
            order.status = "REJECTED"
            order.reject_reason = exc.code
            order.updated_at = datetime.now(UTC)
            await session.flush()
            result = _order_item(order, None)
            _log_decision(req_for_log, decision, f"REJECTED:{exc.code}")

    if result is not None and user_id is not None:
        notify_portfolio_updated(user_id)
    return result


async def list_orders(session: AsyncSession, user_id: uuid.UUID,
                      order_status: str = "OPEN") -> list[dict[str, Any]]:
    """Kullanıcının belirtilen durumdaki emirlerini en yeniden eskiye listeler."""
    account_id = (await session.execute(
        select(Account.id).where(Account.user_id == user_id)
    )).scalar_one()
    rows = (await session.execute(
        select(Order, Trade.id)
        .outerjoin(Trade, Trade.order_id == Order.id)
        .where(Order.account_id == account_id, Order.status == order_status)
        .order_by(Order.created_at.desc(), Order.id.desc())
    )).all()
    return [_order_item(order, trade_id) for order, trade_id in rows]


async def cancel_order(session: AsyncSession, user_id: uuid.UUID,
                       order_id: uuid.UUID) -> dict[str, Any]:
    """Kullanıcının kendi açık emrini iptal eder. Yoksa veya başkasınınsa 404, OPEN değilse 409."""
    if session.in_transaction():
        await session.commit()
    async with session.begin():
        account = (await session.execute(
            select(Account).where(Account.user_id == user_id).with_for_update()
        )).scalar_one()
        order = (await session.execute(
            select(Order)
            .where(Order.id == order_id, Order.account_id == account.id)
            .with_for_update()
        )).scalar_one_or_none()
        if order is None:
            raise AppError(404, "ORDER_NOT_FOUND", "Emir bulunamadı.")
        if order.status != "OPEN":
            raise AppError(409, "ORDER_NOT_OPEN", "Yalnızca açık emirler iptal edilebilir.")
        order.status = "CANCELLED"
        order.updated_at = datetime.now(UTC)
        await session.flush()
        result = _order_item(order, None)
    notify_portfolio_updated(user_id)
    notify_order_updated(user_id, result)
    return result


async def _write_position(session: AsyncSession, account_id: uuid.UUID, symbol: str,
                          position: Position | None, after: PositionAfter) -> None:
    if position is None:
        session.add(Position(account_id=account_id, symbol=symbol, quantity=after.quantity,
                             cost_basis=after.cost_basis))
    else:
        position.quantity = after.quantity
        position.cost_basis = after.cost_basis
        position.updated_at = datetime.now(UTC)
    await session.flush()


def _response(order: Order, trade: Trade, fill: Fill, cash_after: Decimal,
              received_at: datetime) -> dict[str, Any]:
    return {
        "order_id": str(order.id),
        "trade_id": str(trade.id),
        "symbol": order.symbol,
        "side": fill.side,
        "fill_price": fmt(fill.price),
        "quantity": fmt(fill.quantity),
        "fee": fmt(fill.fee),
        "cash_after": fmt(cash_after),
        "quote": {"bid": fmt(trade.bid), "ask": fmt(trade.ask),
                  "received_at": iso_utc(received_at)},
    }


def _open_order_response(order: Order) -> dict[str, Any]:
    return {
        "order_id": str(order.id),
        "status": order.status,
        "type": order.order_type,
        "side": order.side,
        "symbol": order.symbol,
        "quantity": fmt(order.requested_quantity),
        "limit_price": fmt(order.limit_price) if order.limit_price is not None else None,
        "stop_price": fmt(order.stop_price) if order.stop_price is not None else None,
        "created_at": iso_utc(order.created_at),
    }


def _order_item(order: Order, trade_id: uuid.UUID | None = None) -> dict[str, Any]:
    return {
        "order_id": str(order.id),
        "status": order.status,
        "type": order.order_type,
        "side": order.side,
        "symbol": order.symbol,
        "quantity": fmt(order.requested_quantity),
        "limit_price": fmt(order.limit_price) if order.limit_price is not None else None,
        "stop_price": fmt(order.stop_price) if order.stop_price is not None else None,
        "reject_reason": order.reject_reason,
        "trade_id": str(trade_id) if trade_id is not None else None,
        "created_at": iso_utc(order.created_at),
        "updated_at": iso_utc(order.updated_at),
    }
