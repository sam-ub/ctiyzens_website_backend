"""Add an optional report file on each project stage.

Revision ID: a1b2c3d4e5f7
Revises: f0a1b2c3d4e5
Create Date: 2026-10-04
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a1b2c3d4e5f7"
down_revision: str | None = "f0a1b2c3d4e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("project_stages", sa.Column("report_url", sa.Text(), nullable=True))
    op.add_column(
        "project_stages",
        sa.Column("report_filename", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("project_stages", "report_filename")
    op.drop_column("project_stages", "report_url")
