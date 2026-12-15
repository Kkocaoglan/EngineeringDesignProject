"""Sahte para yatırma/çekme şemaları (K1 · #124)."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, field_validator

from app.orders.schemas import DecimalStr

MAX_TRANSFER_AMOUNT = Decimal("1000000")
TransferKind = Literal["DEPOSIT", "WITHDRAW"]


class TransferIn(BaseModel):
    amount: DecimalStr

    @field_validator("amount")
    @classmethod
    def _validate_amount(cls, v: str) -> str:
        val = Decimal(v)
        if val <= 0:
            raise ValueError("Tutar 0'dan büyük olmalı.")
        if val > MAX_TRANSFER_AMOUNT:
            raise ValueError("Tutar en fazla 1000000 olabilir.")
        return v


class TransferOut(BaseModel):
    entry_id: str
    kind: TransferKind
    amount: str
    cash_after: str
    created_at: str


class TransferItem(BaseModel):
    entry_id: str
    kind: TransferKind
    amount: str
    created_at: str
