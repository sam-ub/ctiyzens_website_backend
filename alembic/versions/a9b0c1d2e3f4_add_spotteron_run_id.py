"""Add spotteron_api.run_id FK and backfill

Revision ID: a9b0c1d2e3f4
Revises: b8c9d0e1f2a3
Create Date: 2026-09-01

Nullable run_id -> runs._id (many observations per run). Backfill from
spotteron_api.spotted_at::date + city -> runs.date + city. Unmatched
rows stay NULL. spotted_by is not linked to user_profiles.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.db.fk_backfill import SPOTTERON_STATEMENTS

revision: str = "a9b0c1d2e3f4"
down_revision: Union[str, None] = "b8c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("spotteron_api", sa.Column("run_id", sa.Integer(), nullable=True))

    for stmt in SPOTTERON_STATEMENTS:
        op.execute(stmt)

    op.create_foreign_key(
        "fk_spotteron_api_run_id_runs",
        "spotteron_api",
        "runs",
        ["run_id"],
        ["_id"],
    )
    op.create_index("ix_spotteron_api_run_id", "spotteron_api", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_spotteron_api_run_id", table_name="spotteron_api")
    op.drop_constraint("fk_spotteron_api_run_id_runs", "spotteron_api", type_="foreignkey")
    op.drop_column("spotteron_api", "run_id")
