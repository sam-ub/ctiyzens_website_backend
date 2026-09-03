"""Add runs.spotteron_activity_id for the mobile-app activity.

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
Create Date: 2026-09-03
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d2e3f4a5b6c7"
down_revision: str | None = "c1d2e3f4a5b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "runs",
        sa.Column("spotteron_activity_id", sa.Integer(), nullable=True),
    )
    op.create_index(
        "ix_runs_spotteron_activity_id",
        "runs",
        ["spotteron_activity_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_runs_spotteron_activity_id", table_name="runs")
    op.drop_column("runs", "spotteron_activity_id")
