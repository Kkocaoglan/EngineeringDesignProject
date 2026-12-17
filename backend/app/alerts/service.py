"""Fiyat alarmı servisi: oluşturma, listeleme ve iptal (K3 · Issue #126).

Kurallar (docs/api.md · #122):
- Hesap başına en fazla 20 ACTIVE alarm (aşılırsa 422 TOO_MANY_ALERTS).
- Bilinmeyen sembol → 422 FILTER_VIOLATION.
- DELETE /alerts/{id}: kullanıcı yalnızca kendi alarmını iptal edebilir; yoksa veya başkasınınsa
  aynı 404 ALERT_NOT_FOUND döner.
- GET /alerts: önce ACTIVE alarmlar (en yeniden eskiye), sonra son 20 TRIGGERED alarm.
- Tüm fiyatlar Decimal + app/money.py (q8, fmt) ile işlenir; asla float kullanılmaz.
"""

import uuid
from decimal import Decimal
from typing import cast

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.schemas import AlertDirection, AlertOut, AlertStatus, ClearedAlertsOut
from app.config import get_settings
from app.errors import AppError
from app.market.clock import iso_utc
from app.models import Account, PriceAlert
from app.money import fmt, q8

MAX_ACTIVE_ALERTS = 20
TRIGGERED_HISTORY_LIMIT = 20


def to_alert_out(alert: PriceAlert) -> AlertOut:
    """PriceAlert ORM nesnesini API sözleşmesindeki AlertOut şemasına çevirir."""
    return AlertOut(
        id=str(alert.id),
        symbol=alert.symbol,
        direction=cast(AlertDirection, alert.direction),
        price=fmt(alert.price),
        status=cast(AlertStatus, alert.status),
        created_at=iso_utc(alert.created_at),
        triggered_at=iso_utc(alert.triggered_at) if alert.triggered_at is not None else None,
        triggered_price=fmt(alert.triggered_price) if alert.triggered_price is not None else None,
    )


async def create_alert(
    session: AsyncSession,
    user_id: uuid.UUID,
    symbol: str,
    direction: AlertDirection,
    price: Decimal,
) -> AlertOut:
    """Kullanıcı için yeni ACTIVE fiyat alarmı oluşturur."""
    sym = symbol.upper()
    if sym not in get_settings().symbol_list:
        raise AppError(422, "FILTER_VIOLATION", f"{sym} desteklenen semboller arasında değil.")
    normalized_price = q8(price)
    if normalized_price <= 0:
        raise AppError(422, "VALIDATION_ERROR", "Alarm fiyatı 0'dan büyük olmalı.")

    if session.in_transaction():
        await session.commit()

    async with session.begin():
        account = (
            await session.execute(
                select(Account).where(Account.user_id == user_id).with_for_update()
            )
        ).scalar_one()

        active_count = (
            await session.execute(
                select(func.count(PriceAlert.id)).where(
                    PriceAlert.account_id == account.id,
                    PriceAlert.status == "ACTIVE",
                )
            )
        ).scalar_one()
        if active_count >= MAX_ACTIVE_ALERTS:
            raise AppError(
                422,
                "TOO_MANY_ALERTS",
                f"Hesap başına en fazla {MAX_ACTIVE_ALERTS} aktif alarm bulunabilir.",
            )

        alert = PriceAlert(
            account_id=account.id,
            symbol=sym,
            direction=direction,
            price=normalized_price,
            status="ACTIVE",
        )
        session.add(alert)
        await session.flush()
        await session.refresh(alert)
        return to_alert_out(alert)


async def list_alerts(session: AsyncSession, user_id: uuid.UUID) -> list[AlertOut]:
    """Önce tüm ACTIVE alarmlar (en yeniden eskiye), sonra son 20 TRIGGERED alarm."""
    account_id = (
        await session.execute(select(Account.id).where(Account.user_id == user_id))
    ).scalar_one()

    active_rows = (
        await session.execute(
            select(PriceAlert)
            .where(PriceAlert.account_id == account_id, PriceAlert.status == "ACTIVE")
            .order_by(PriceAlert.created_at.desc(), PriceAlert.id.desc())
        )
    ).scalars().all()

    triggered_rows = (
        await session.execute(
            select(PriceAlert)
            .where(PriceAlert.account_id == account_id, PriceAlert.status == "TRIGGERED")
            .order_by(PriceAlert.triggered_at.desc(), PriceAlert.id.desc())
            .limit(TRIGGERED_HISTORY_LIMIT)
        )
    ).scalars().all()

    return [to_alert_out(a) for a in active_rows] + [to_alert_out(a) for a in triggered_rows]


async def cancel_alert(
    session: AsyncSession,
    user_id: uuid.UUID,
    alert_id: uuid.UUID,
) -> AlertOut:
    """Kullanıcının kendi alarmını iptal eder; yoksa veya başkasınınsa 404 ALERT_NOT_FOUND."""
    if session.in_transaction():
        await session.commit()

    async with session.begin():
        account = (
            await session.execute(
                select(Account).where(Account.user_id == user_id).with_for_update()
            )
        ).scalar_one()
        alert = (
            await session.execute(
                select(PriceAlert)
                .where(PriceAlert.id == alert_id, PriceAlert.account_id == account.id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if alert is None:
            raise AppError(404, "ALERT_NOT_FOUND", "Alarm bulunamadı.")
        if alert.status != "ACTIVE":
            raise AppError(409, "ALERT_NOT_ACTIVE", "Yalnızca aktif alarmlar iptal edilebilir.")
        alert.status = "CANCELLED"
        await session.flush()
        return to_alert_out(alert)


async def clear_triggered_alerts(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> ClearedAlertsOut:
    """Kullanıcının yalnızca kendi TRIGGERED alarmlarını CANCELLED yaparak listeden temizler."""
    if session.in_transaction():
        await session.commit()

    async with session.begin():
        account = (
            await session.execute(
                select(Account).where(Account.user_id == user_id).with_for_update()
            )
        ).scalar_one()
        result = await session.execute(
            update(PriceAlert)
            .where(PriceAlert.account_id == account.id, PriceAlert.status == "TRIGGERED")
            .values(status="CANCELLED")
        )
        return ClearedAlertsOut(cleared=int(result.rowcount or 0))
