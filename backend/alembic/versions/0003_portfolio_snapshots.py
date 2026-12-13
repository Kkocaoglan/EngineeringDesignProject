"""portfolio_snapshots: dakikada bir portföy değeri kaydı

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-14
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(28, 8)
UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "portfolio_snapshots",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("account_id", UUID, sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("equity", MONEY, nullable=False),
        sa.Column("taken_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.CheckConstraint("equity >= 0", name="ck_portfolio_snapshots_equity_nonneg"),
    )
    op.create_index("ix_portfolio_snapshots_account_taken", "portfolio_snapshots",
                    ["account_id", "taken_at"])


def downgrade() -> None:
    op.drop_index("ix_portfolio_snapshots_account_taken", table_name="portfolio_snapshots")
    op.drop_table("portfolio_snapshots")
