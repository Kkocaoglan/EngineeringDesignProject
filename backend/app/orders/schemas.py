from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints, model_validator

# Para/miktar API'de her zaman STRING. JSON sayı (0.01) gönderilirse 422 döner: float'a hiç
# dönüşmeden Decimal(str) ile okunur.
DecimalStr = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,12}(\.[0-9]{1,8})?$")]
Symbol = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{2,20}$")]
OrderType = Literal["MARKET", "LIMIT", "STOP"]
OrderStatus = Literal["OPEN", "FILLED", "CANCELLED", "REJECTED"]


class OrderIn(BaseModel):
    symbol: Symbol
    side: Literal["BUY", "SELL"]
    quantity: DecimalStr | None = None
    quote_amount: DecimalStr | None = None
    type: OrderType = "MARKET"
    limit_price: DecimalStr | None = None
    stop_price: DecimalStr | None = None
    expected_price: DecimalStr | None = None  # önizlemedeki ask/bid; K2 her zaman gönderir

    @model_validator(mode="after")
    def _validate_order_type_fields(self) -> "OrderIn":
        if self.quantity is not None and self.quote_amount is not None:
            raise ValueError("quantity ve quote_amount aynı anda gönderilemez.")
        if self.quantity is None and self.quote_amount is None:
            raise ValueError("quantity veya quote_amount alanlarından biri zorunlu.")
        if self.quote_amount is not None:
            if self.type != "MARKET" or self.side != "BUY":
                raise ValueError("quote_amount yalnızca MARKET BUY emirlerinde kullanılabilir.")
            if Decimal(self.quote_amount) <= 0:
                raise ValueError("quote_amount 0'dan büyük olmalı.")
        if self.type == "MARKET":
            if self.limit_price is not None or self.stop_price is not None:
                raise ValueError("MARKET emirde limit_price veya stop_price gönderilemez.")
            return self
        if self.type == "LIMIT":
            if self.limit_price is None:
                raise ValueError("LIMIT emirde limit_price zorunlu.")
            if Decimal(self.limit_price) <= 0:
                raise ValueError("limit_price 0'dan büyük olmalı.")
            if self.stop_price is not None:
                raise ValueError("LIMIT emirde stop_price gönderilemez.")
            return self
        if self.side != "SELL":
            raise ValueError("STOP emir yalnızca SELL olabilir.")
        if self.stop_price is None:
            raise ValueError("STOP emirde stop_price zorunlu.")
        if Decimal(self.stop_price) <= 0:
            raise ValueError("stop_price 0'dan büyük olmalı.")
        if self.limit_price is not None:
            raise ValueError("STOP emirde limit_price gönderilemez.")
        return self


class QuoteOut(BaseModel):
    bid: str
    ask: str
    received_at: str


class OrderOut(BaseModel):
    order_id: str
    trade_id: str
    symbol: str
    side: str
    fill_price: str
    quantity: str
    fee: str
    cash_after: str
    quote: QuoteOut


class OpenOrderOut(BaseModel):
    order_id: str
    status: Literal["OPEN"]
    type: Literal["LIMIT", "STOP"]
    side: Literal["BUY", "SELL"]
    symbol: str
    quantity: str
    limit_price: str | None
    stop_price: str | None
    created_at: str


class OrderItemOut(BaseModel):
    order_id: str
    status: OrderStatus
    type: OrderType
    side: Literal["BUY", "SELL"]
    symbol: str
    quantity: str
    limit_price: str | None
    stop_price: str | None
    reject_reason: str | None
    trade_id: str | None
    created_at: str
    updated_at: str


class TradeOut(BaseModel):
    id: str
    order_id: str
    symbol: str
    side: str
    quantity: str
    price: str
    notional: str
    fee: str
    realized_pnl: str
    bid: str
    ask: str
    quote_received_at: str
    created_at: str
    source: str


class TradePage(BaseModel):
    items: list[TradeOut]
    next_cursor: str | None  # null → son sayfa
