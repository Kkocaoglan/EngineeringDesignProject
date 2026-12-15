"""POST /account/deposit, POST /account/withdraw ve GET /account/transfers (K1 · #124)."""

import uuid
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Header, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.schemas import TransferIn, TransferItem, TransferOut
from app.account.service import deposit, list_transfers, withdraw
from app.auth.deps import current_user
from app.db import get_session
from app.errors import AppError
from app.models import User
from app.ratelimit import order_limiter

router = APIRouter(tags=["account"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]
UserDep = Annotated[User, Depends(current_user)]


def _parse_key(raw: str | None) -> uuid.UUID:
    if not raw:
        raise AppError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key başlığı zorunlu.")
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise AppError(400, "IDEMPOTENCY_KEY_INVALID", "Idempotency-Key bir UUID olmalı.") from exc


@router.post(
    "/account/deposit",
    status_code=status.HTTP_201_CREATED,
    response_model=TransferOut,
)
async def create_deposit(
    body: TransferIn,
    user: UserDep,
    session: SessionDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> TransferOut:
    order_limiter.hit(str(user.id))
    return await deposit(session, user.id, Decimal(body.amount), _parse_key(idempotency_key))


@router.post(
    "/account/withdraw",
    status_code=status.HTTP_201_CREATED,
    response_model=TransferOut,
)
async def create_withdraw(
    body: TransferIn,
    user: UserDep,
    session: SessionDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> TransferOut:
    order_limiter.hit(str(user.id))
    return await withdraw(session, user.id, Decimal(body.amount), _parse_key(idempotency_key))


@router.get("/account/transfers", response_model=list[TransferItem])
async def get_transfers(user: UserDep, session: SessionDep) -> list[TransferItem]:
    """Kullanıcının son 50 yatırma/çekme kaydı, en yeniden eskiye."""
    return await list_transfers(session, user.id, limit=50)
