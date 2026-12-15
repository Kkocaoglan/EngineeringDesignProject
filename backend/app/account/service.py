"""Hesap bakiyesi ve sahte para yatırma/çekme servisi (K1 · #124).

reserved_cash ve available_cash #125 (limit/stop emirler) ile paylaşılır.
"""

import hashlib
import uuid
from decimal import Decimal
from typing import cast

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.schemas import MAX_TRANSFER_AMOUNT, TransferItem, TransferKind, TransferOut
from app.config import get_settings
from app.errors import AppError
from app.market.clock import iso_utc
from app.models import Account, CashEntry, Order
from app.money import fmt, mul, q8
from app.stream.broadcaster import notify_portfolio_updated


def transfer_request_hash(kind: TransferKind, amount: Decimal) -> str:
    """Transfer içeriğinin özeti. Sayılar normalize edilir: "500" ile "500.00" aynıdır."""
    raw = f"{kind}|{fmt(amount)}"
    return hashlib.sha256(raw.encode()).hexdigest()


async def reserved_cash(
    session: AsyncSession, account_id: uuid.UUID, fee_rate: Decimal
) -> Decimal:
    """Açık LIMIT BUY emirlerinin ayırdığı toplam nakit."""
    rows = (
        await session.execute(
            select(Order.requested_quantity, Order.limit_price).where(
                Order.account_id == account_id,
                Order.status == "OPEN",
                Order.order_type == "LIMIT",
                Order.side == "BUY",
            )
        )
    ).all()
    factor = Decimal("1") + fee_rate
    total = Decimal("0")
    for qty, limit_price in rows:
        if limit_price is None:
            continue
        total += mul(mul(qty, limit_price), factor)
    return q8(total)


async def available_cash(
    session: AsyncSession, account: Account, fee_rate: Decimal
) -> Decimal:
    """Hesabın çekme veya yeni alım için kullanılabilir nakdi."""
    reserved = await reserved_cash(session, account.id, fee_rate)
    return q8(account.cash - reserved)


def _validate_amount(amount: Decimal) -> Decimal:
    if amount <= 0:
        raise AppError(422, "VALIDATION_ERROR", "Tutar 0'dan büyük olmalı.")
    if amount > MAX_TRANSFER_AMOUNT:
        raise AppError(422, "VALIDATION_ERROR", "Tutar en fazla 1000000 olabilir.")
    normalized = q8(amount)
    if normalized != amount:
        raise AppError(422, "VALIDATION_ERROR", "Tutar en fazla 8 ondalık basamak olabilir.")
    return normalized


async def _find_transfer(
    session: AsyncSession, account_id: uuid.UUID, key: uuid.UUID
) -> CashEntry | None:
    return (
        await session.execute(
            select(CashEntry).where(
                CashEntry.account_id == account_id,
                CashEntry.idempotency_key == key,
            )
        )
    ).scalar_one_or_none()


async def _cash_after_entry(
    session: AsyncSession, account: Account, entry: CashEntry
) -> Decimal:
    """Tekrarlanan istekte ilk cevaptaki cash_after değerini defterden hesaplar."""
    newer_exists = (
        await session.execute(
            select(CashEntry.id)
            .where(
                CashEntry.account_id == account.id,
                CashEntry.created_at > entry.created_at,
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if newer_exists is None:
        return q8(account.cash)
    total = (
        await session.execute(
            select(func.coalesce(func.sum(CashEntry.amount), Decimal("0"))).where(
                CashEntry.account_id == account.id,
                or_(
                    CashEntry.kind == "INITIAL",
                    CashEntry.created_at < entry.created_at,
                    and_(
                        CashEntry.created_at == entry.created_at,
                        CashEntry.id <= entry.id,
                    ),
                ),
            )
        )
    ).scalar_one()
    return q8(Decimal(str(total)))


async def _replay_transfer(
    session: AsyncSession, account: Account, entry: CashEntry, req_hash: str
) -> TransferOut:
    if entry.request_hash != req_hash:
        raise AppError(
            422,
            "IDEMPOTENCY_KEY_REUSED",
            "Bu Idempotency-Key farklı bir transfer için kullanılmış.",
        )
    cash_after = await _cash_after_entry(session, account, entry)
    return TransferOut(
        entry_id=str(entry.id),
        kind=cast(TransferKind, entry.kind),
        amount=fmt(abs(entry.amount)),
        cash_after=fmt(cash_after),
        created_at=iso_utc(entry.created_at),
    )


async def _transfer(
    session: AsyncSession,
    user_id: uuid.UUID,
    kind: TransferKind,
    amount: Decimal,
    idempotency_key: uuid.UUID,
) -> TransferOut:
    normalized = _validate_amount(amount)
    req_hash = transfer_request_hash(kind, normalized)
    if session.in_transaction():
        # current_user okumasının açtığı salt-okunur transaction'ı kapatıp temiz başlıyoruz.
        await session.commit()

    created = False
    try:
        async with session.begin():
            account = (
                await session.execute(
                    select(Account).where(Account.user_id == user_id).with_for_update()
                )
            ).scalar_one()
            existing = await _find_transfer(session, account.id, idempotency_key)
            if existing is not None:
                return await _replay_transfer(session, account, existing, req_hash)

            if kind == "WITHDRAW":
                avail = await available_cash(session, account, get_settings().fee_rate)
                if normalized > avail:
                    raise AppError(
                        422,
                        "INSUFFICIENT_FUNDS",
                        f"Yetersiz kullanılabilir bakiye: istenen {fmt(normalized)}, "
                        f"mevcut {fmt(avail)}.",
                    )

            delta = normalized if kind == "DEPOSIT" else -normalized
            entry = CashEntry(
                account_id=account.id,
                amount=delta,
                kind=kind,
                trade_id=None,
                idempotency_key=idempotency_key,
                request_hash=req_hash,
            )
            session.add(entry)
            account.cash = q8(account.cash + delta)
            await session.flush()
            await session.refresh(entry)
            result = TransferOut(
                entry_id=str(entry.id),
                kind=kind,
                amount=fmt(normalized),
                cash_after=fmt(account.cash),
                created_at=iso_utc(entry.created_at),
            )
            created = True
    except IntegrityError:
        # Kilitten kaçan nadir yarışta UNIQUE(account_id, idempotency_key) devreye girer.
        async with session.begin():
            account = (
                await session.execute(select(Account).where(Account.user_id == user_id))
            ).scalar_one()
            existing = await _find_transfer(session, account.id, idempotency_key)
            if existing is None:
                raise
            return await _replay_transfer(session, account, existing, req_hash)

    if created:
        notify_portfolio_updated(user_id)
    return result


async def deposit(
    session: AsyncSession,
    user_id: uuid.UUID,
    amount: Decimal,
    idempotency_key: uuid.UUID,
) -> TransferOut:
    """Hesaba sahte para yatırır."""
    return await _transfer(session, user_id, "DEPOSIT", amount, idempotency_key)


async def withdraw(
    session: AsyncSession,
    user_id: uuid.UUID,
    amount: Decimal,
    idempotency_key: uuid.UUID,
) -> TransferOut:
    """Hesaptan kullanılabilir bakiye sınırında sahte para çeker."""
    return await _transfer(session, user_id, "WITHDRAW", amount, idempotency_key)


async def list_transfers(
    session: AsyncSession,
    user_id: uuid.UUID,
    limit: int = 50,
) -> list[TransferItem]:
    """Kullanıcının yatırma/çekme geçmişini en yeniden eskiye döner (en fazla limit)."""
    account_id = (
        await session.execute(select(Account.id).where(Account.user_id == user_id))
    ).scalar_one()
    rows = (
        await session.execute(
            select(CashEntry)
            .where(
                CashEntry.account_id == account_id,
                CashEntry.kind.in_(("DEPOSIT", "WITHDRAW")),
            )
            .order_by(CashEntry.created_at.desc(), CashEntry.id.desc())
            .limit(limit)
        )
    ).scalars().all()
    return [
        TransferItem(
            entry_id=str(entry.id),
            kind=cast(TransferKind, entry.kind),
            amount=fmt(abs(entry.amount)),
            created_at=iso_utc(entry.created_at),
        )
        for entry in rows
    ]
