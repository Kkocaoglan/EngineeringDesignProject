"""Fiyat alarmı şemaları (K3 · Issue #126 / sözleşme #122)."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, field_validator

from app.orders.schemas import DecimalStr, Symbol

AlertDirection = Literal["ABOVE", "BELOW"]
AlertStatus = Literal["ACTIVE", "TRIGGERED", "CANCELLED"]


class AlertIn(BaseModel):
    symbol: Symbol
    direction: AlertDirection
    price: DecimalStr

    @field_validator("price")
    @classmethod
    def _validate_price_positive(cls, value: str) -> str:
        if Decimal(value) <= 0:
            raise ValueError("Alarm fiyatı 0'dan büyük olmalı.")
        return value


class AlertOut(BaseModel):
    id: str
    symbol: str
    direction: AlertDirection
    price: str
    status: AlertStatus
    created_at: str
    triggered_at: str | None
    triggered_price: str | None


class ClearedAlertsOut(BaseModel):
    cleared: int
