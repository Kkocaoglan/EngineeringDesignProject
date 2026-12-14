"""trades.source: işlem anındaki piyasa veri kaynağı (live/replay/random)

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-14
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "trades",
        sa.Column("source", sa.String(10), nullable=False, server_default="live"),
    )
    op.create_check_constraint(
        "ck_trades_source",
        "trades",
        "source IN ('live', 'replay', 'random')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_trades_source", "trades", type_="check")
    op.drop_column("trades", "source")
