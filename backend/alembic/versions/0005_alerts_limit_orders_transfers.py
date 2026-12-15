"""price_alerts, limit/stop emir alanları ve DEPOSIT/WITHDRAW nakit kayıtları

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-15
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(28, 8)
UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.drop_constraint("ck_cash_entries_kind", "cash_entries", type_="check")
    op.create_check_constraint(
        "ck_cash_entries_kind",
        "cash_entries",
        "kind IN ('INITIAL', 'BUY', 'SELL', 'DEPOSIT', 'WITHDRAW')",
    )
    op.add_column("cash_entries", sa.Column("idempotency_key", UUID, nullable=True))
    op.add_column("cash_entries", sa.Column("request_hash", sa.String(64), nullable=True))
    op.create_unique_constraint(
        "uq_cash_entries_account_key",
        "cash_entries",
        ["account_id", "idempotency_key"],
    )
    op.create_check_constraint(
        "ck_cash_entries_transfer",
        "cash_entries",
        "(kind NOT IN ('DEPOSIT', 'WITHDRAW')) OR "
        "(idempotency_key IS NOT NULL AND trade_id IS NULL AND "
        "((kind = 'DEPOSIT' AND amount > 0) OR (kind = 'WITHDRAW' AND amount < 0)))",
    )

    op.add_column(
        "orders",
        sa.Column("order_type", sa.String(8), nullable=False, server_default="MARKET"),
    )
    op.add_column("orders", sa.Column("limit_price", MONEY, nullable=True))
    op.add_column("orders", sa.Column("stop_price", MONEY, nullable=True))
    op.add_column("orders", sa.Column("reject_reason", sa.String(64), nullable=True))
    op.add_column(
        "orders",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.drop_constraint("ck_orders_status", "orders", type_="check")
    op.create_check_constraint(
        "ck_orders_status",
        "orders",
        "status IN ('OPEN', 'FILLED', 'CANCELLED', 'REJECTED')",
    )
    op.create_check_constraint(
        "ck_orders_type",
        "orders",
        "order_type IN ('MARKET', 'LIMIT', 'STOP')",
    )
    op.create_check_constraint(
        "ck_orders_limit_price",
        "orders",
        "(order_type = 'LIMIT') = (limit_price IS NOT NULL) "
        "AND (limit_price IS NULL OR limit_price > 0)",
    )
    op.create_check_constraint(
        "ck_orders_stop_price",
        "orders",
        "(order_type = 'STOP') = (stop_price IS NOT NULL) "
        "AND (stop_price IS NULL OR stop_price > 0)",
    )
    op.create_check_constraint(
        "ck_orders_stop_sell",
        "orders",
        "order_type <> 'STOP' OR side = 'SELL'",
    )
    op.create_index(
        "ix_orders_open_symbol",
        "orders",
        ["symbol"],
        postgresql_where=sa.text("status = 'OPEN'"),
    )

    op.create_table(
        "price_alerts",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("account_id", UUID, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("direction", sa.String(5), nullable=False),
        sa.Column("price", MONEY, nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="ACTIVE"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("triggered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("triggered_price", MONEY, nullable=True),
        sa.CheckConstraint("direction IN ('ABOVE', 'BELOW')", name="ck_price_alerts_direction"),
        sa.CheckConstraint("price > 0", name="ck_price_alerts_price"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'TRIGGERED', 'CANCELLED')",
            name="ck_price_alerts_status",
        ),
    )
    op.create_index("ix_price_alerts_account_id", "price_alerts", ["account_id"])
    op.create_index(
        "ix_price_alerts_active_symbol",
        "price_alerts",
        ["symbol"],
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )


def downgrade() -> None:
    op.drop_index("ix_price_alerts_active_symbol", table_name="price_alerts")
    op.drop_index("ix_price_alerts_account_id", table_name="price_alerts")
    op.drop_table("price_alerts")

    op.drop_index("ix_orders_open_symbol", table_name="orders")
    op.drop_constraint("ck_orders_stop_sell", "orders", type_="check")
    op.drop_constraint("ck_orders_stop_price", "orders", type_="check")
    op.drop_constraint("ck_orders_limit_price", "orders", type_="check")
    op.drop_constraint("ck_orders_type", "orders", type_="check")
    op.drop_constraint("ck_orders_status", "orders", type_="check")
    op.create_check_constraint("ck_orders_status", "orders", "status IN ('FILLED')")
    op.drop_column("orders", "updated_at")
    op.drop_column("orders", "reject_reason")
    op.drop_column("orders", "stop_price")
    op.drop_column("orders", "limit_price")
    op.drop_column("orders", "order_type")

    op.drop_constraint("ck_cash_entries_transfer", "cash_entries", type_="check")
    op.drop_constraint("uq_cash_entries_account_key", "cash_entries", type_="unique")
    op.drop_column("cash_entries", "request_hash")
    op.drop_column("cash_entries", "idempotency_key")
    op.drop_constraint("ck_cash_entries_kind", "cash_entries", type_="check")
    op.create_check_constraint(
        "ck_cash_entries_kind",
        "cash_entries",
        "kind IN ('INITIAL', 'BUY', 'SELL')",
    )
