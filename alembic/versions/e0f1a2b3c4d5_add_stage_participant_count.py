"""Optional headcount on each project stage.

Revision ID: e0f1a2b3c4d5
Revises: d9e0f1a2b3c4
Create Date: 2026-10-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e0f1a2b3c4d5"
down_revision: str | None = "d9e0f1a2b3c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "project_stages",
        sa.Column("participant_count", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        "participant_count_non_negative",
        "project_stages",
        "participant_count IS NULL OR participant_count >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "participant_count_non_negative",
        "project_stages",
        type_="check",
    )
    op.drop_column("project_stages", "participant_count")
