"""Add runs.organiser_id and backfill from organiser_email_address

Revision ID: c3d4e5f6a1b2
Revises: b2c3d4e5f6a1
Create Date: 2026-08-30

Nullable FK to user_profiles.id. organiser_email_address stays as the
WordPress email string. Unmatched emails remain NULL.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.db.fk_backfill import ORGANISER_BACKFILL

revision: str = "c3d4e5f6a1b2"
down_revision: Union[str, None] = "b2c3d4e5f6a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("organiser_id", sa.Integer(), nullable=True))
    op.execute(ORGANISER_BACKFILL)
    op.create_foreign_key(
        "fk_runs_organiser_id_user_profiles",
        "runs",
        "user_profiles",
        ["organiser_id"],
        ["id"],
    )
    op.create_index("ix_runs_organiser_id", "runs", ["organiser_id"])


def downgrade() -> None:
    op.drop_index("ix_runs_organiser_id", table_name="runs")
    op.drop_constraint("fk_runs_organiser_id_user_profiles", "runs", type_="foreignkey")
    op.drop_column("runs", "organiser_id")
