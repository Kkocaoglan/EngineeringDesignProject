"""K1'in tabloları. Para ve miktar her zaman NUMERIC(28,8) — asla float."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

MONEY = Numeric(28, 8)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "username IS NULL OR username ~ '^[A-Za-z0-9][A-Za-z0-9_.-]{2,31}$'",
            name="ck_users_username_format",
        ),
        Index(
            "uq_users_username_lower",
            text("lower(username)"),
            unique=True,
            postgresql_where=text("username IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    username: Mapped[str | None] = mapped_column(String(32), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (CheckConstraint("cash >= 0", name="ck_accounts_cash_nonneg"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), unique=True)
    cash: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(10), default="USDT")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CashEntry(Base):
    """Nakit hareketleri. accounts.cash her zaman bu tablonun toplamına eşit olmalı.
    Sadece eklemeye açık (UPDATE/DELETE trigger ile reddedilir)."""

    __tablename__ = "cash_entries"
    __table_args__ = (
        UniqueConstraint("account_id", "idempotency_key", name="uq_cash_entries_account_key"),
        CheckConstraint(
            "kind IN ('INITIAL', 'BUY', 'SELL', 'DEPOSIT', 'WITHDRAW')",
            name="ck_cash_entries_kind",
        ),
        CheckConstraint(
            "(kind NOT IN ('DEPOSIT', 'WITHDRAW')) OR "
            "(idempotency_key IS NOT NULL AND trade_id IS NULL AND "
            "((kind = 'DEPOSIT' AND amount > 0) OR (kind = 'WITHDRAW' AND amount < 0)))",
            name="ck_cash_entries_transfer",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    kind: Mapped[str] = mapped_column(String(16))
    trade_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("trades.id", name="fk_cash_entries_trade"), nullable=True
    )
    idempotency_key: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Asset(Base):
    """Borsa kuralları. Şema K1'in, içeriği K3 doldurur (exchangeInfo)."""

    __tablename__ = "assets"
    __table_args__ = (
        CheckConstraint("tick_size > 0 AND step_size > 0", name="ck_assets_steps_positive"),
        CheckConstraint("min_qty >= 0 AND min_notional >= 0", name="ck_assets_mins_nonneg"),
    )

    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    base_asset: Mapped[str] = mapped_column(String(10))
    quote_asset: Mapped[str] = mapped_column(String(10))
    tick_size: Mapped[Decimal] = mapped_column(MONEY)
    step_size: Mapped[Decimal] = mapped_column(MONEY)
    min_qty: Mapped[Decimal] = mapped_column(MONEY)
    min_notional: Mapped[Decimal] = mapped_column(MONEY)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Order(Base):
    """Emir kaydı (MARKET, LIMIT, STOP).
    response: ilk cevabın birebir kopyası; aynı Idempotency-Key ile tekrar gelinirse o döner."""

    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("account_id", "idempotency_key", name="uq_orders_account_key"),
        CheckConstraint("side IN ('BUY', 'SELL')", name="ck_orders_side"),
        CheckConstraint(
            "status IN ('OPEN', 'FILLED', 'CANCELLED', 'REJECTED')",
            name="ck_orders_status",
        ),
        CheckConstraint("order_type IN ('MARKET', 'LIMIT', 'STOP')", name="ck_orders_type"),
        CheckConstraint(
            "(order_type = 'LIMIT') = (limit_price IS NOT NULL) "
            "AND (limit_price IS NULL OR limit_price > 0)",
            name="ck_orders_limit_price",
        ),
        CheckConstraint(
            "(order_type = 'STOP') = (stop_price IS NOT NULL) "
            "AND (stop_price IS NULL OR stop_price > 0)",
            name="ck_orders_stop_price",
        ),
        CheckConstraint("order_type <> 'STOP' OR side = 'SELL'", name="ck_orders_stop_sell"),
        Index("ix_orders_open_symbol", "symbol", postgresql_where=text("status = 'OPEN'")),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    idempotency_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    request_hash: Mapped[str] = mapped_column(String(64))
    symbol: Mapped[str] = mapped_column(String(20))
    side: Mapped[str] = mapped_column(String(4))
    order_type: Mapped[str] = mapped_column(String(8), server_default="MARKET")
    requested_quantity: Mapped[Decimal] = mapped_column(MONEY)
    expected_price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    limit_price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    stop_price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    status: Mapped[str] = mapped_column(String(16))
    reject_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    response: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Trade(Base):
    """Gerçekleşen işlem. Sadece eklemeye açık. O anki bid/ask/received_at kanıt olarak saklanır."""

    __tablename__ = "trades"
    __table_args__ = (
        CheckConstraint("side IN ('BUY', 'SELL')", name="ck_trades_side"),
        CheckConstraint("quantity > 0 AND price > 0", name="ck_trades_positive"),
        CheckConstraint("fee >= 0 AND fee_rate >= 0", name="ck_trades_fee_nonneg"),
        CheckConstraint("source IN ('live', 'replay', 'random')", name="ck_trades_source"),
        Index("ix_trades_account_created", "account_id", "created_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), unique=True)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    symbol: Mapped[str] = mapped_column(String(20))
    side: Mapped[str] = mapped_column(String(4))
    quantity: Mapped[Decimal] = mapped_column(MONEY)
    price: Mapped[Decimal] = mapped_column(MONEY)
    notional: Mapped[Decimal] = mapped_column(MONEY)
    fee: Mapped[Decimal] = mapped_column(MONEY)
    fee_rate: Mapped[Decimal] = mapped_column(MONEY)
    realized_pnl: Mapped[Decimal] = mapped_column(MONEY, server_default="0")
    bid: Mapped[Decimal] = mapped_column(MONEY)
    ask: Mapped[Decimal] = mapped_column(MONEY)
    quote_received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(10), server_default="live")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Position(Base):
    """Eldeki coin miktarı ve kalan maliyet (ağırlıklı ortalama, alış komisyonu dahil).
    Şemayı K3 ile birlikte tanımladık; yazma sadece K1'in emir transaction'ında yapılır."""

    __tablename__ = "positions"
    __table_args__ = (
        UniqueConstraint("account_id", "symbol", name="uq_positions_account_symbol"),
        CheckConstraint("quantity >= 0", name="ck_positions_quantity_nonneg"),
        CheckConstraint("cost_basis >= 0", name="ck_positions_cost_nonneg"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    symbol: Mapped[str] = mapped_column(String(20))
    quantity: Mapped[Decimal] = mapped_column(MONEY)
    cost_basis: Mapped[Decimal] = mapped_column(MONEY)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PortfolioSnapshot(Base):
    """Dakikada bir portföy değeri (equity) kaydı; grafik geçmişi buradan okunur.
    Yazma K3'ün zamanlayıcısında yapılır. Fiyat bayatsa kayıt atlanır, değer uydurulmaz.
    Geçmiş satırlar ileride saklama süresi için silinebilir (trigger yok)."""

    __tablename__ = "portfolio_snapshots"
    __table_args__ = (
        CheckConstraint("equity >= 0", name="ck_portfolio_snapshots_equity_nonneg"),
        Index("ix_portfolio_snapshots_account_taken", "account_id", "taken_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    equity: Mapped[Decimal] = mapped_column(MONEY)
    taken_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PriceAlert(Base):
    """Fiyat alarmı. Hedef fiyata ulaşıldığında bir kez tetiklenir (ABOVE: bid >= price,
    BELOW: bid <= price)."""

    __tablename__ = "price_alerts"
    __table_args__ = (
        CheckConstraint("direction IN ('ABOVE', 'BELOW')", name="ck_price_alerts_direction"),
        CheckConstraint("price > 0", name="ck_price_alerts_price"),
        CheckConstraint(
            "status IN ('ACTIVE', 'TRIGGERED', 'CANCELLED')",
            name="ck_price_alerts_status",
        ),
        Index(
            "ix_price_alerts_active_symbol",
            "symbol",
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), index=True)
    symbol: Mapped[str] = mapped_column(String(20))
    direction: Mapped[str] = mapped_column(String(5))
    price: Mapped[Decimal] = mapped_column(MONEY)
    status: Mapped[str] = mapped_column(String(10), server_default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    triggered_price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
