"""POST/GET/DELETE /alerts fiyat alarmı router'ı (K3 · Issue #126)."""

import uuid
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.schemas import AlertIn, AlertOut, ClearedAlertsOut
from app.alerts.service import (
    cancel_alert,
    clear_triggered_alerts,
    create_alert,
    list_alerts,
)
from app.auth.deps import current_user
from app.db import get_session
from app.models import User

router = APIRouter(tags=["alerts"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]
UserDep = Annotated[User, Depends(current_user)]


@router.post("/alerts", status_code=status.HTTP_201_CREATED, response_model=AlertOut)
async def post_alert(body: AlertIn, user: UserDep, session: SessionDep) -> AlertOut:
    """Yeni aktif fiyat alarmı oluşturur (hesap başına en fazla 20 aktif)."""
    return await create_alert(
        session=session,
        user_id=user.id,
        symbol=body.symbol,
        direction=body.direction,
        price=Decimal(body.price),
    )


@router.get("/alerts", response_model=list[AlertOut])
async def get_alerts(user: UserDep, session: SessionDep) -> list[AlertOut]:
    """Kullanıcının önce aktif alarmlarını, ardından son 20 tetiklenen alarmını döner."""
    return await list_alerts(session=session, user_id=user.id)


@router.delete("/alerts/triggered", response_model=ClearedAlertsOut)
async def delete_triggered_alerts(
    user: UserDep, session: SessionDep
) -> ClearedAlertsOut:
    """Kullanıcının tetiklenmiş (TRIGGERED) alarmlarını temizler (aktif alarmlara dokunmaz)."""
    return await clear_triggered_alerts(session=session, user_id=user.id)


@router.delete("/alerts/{alert_id}", response_model=AlertOut)
async def delete_alert(alert_id: uuid.UUID, user: UserDep, session: SessionDep) -> AlertOut:
    """Kullanıcının kendi alarmını iptal eder (başkasının alarmı da 404 döner)."""
    return await cancel_alert(session=session, user_id=user.id, alert_id=alert_id)
