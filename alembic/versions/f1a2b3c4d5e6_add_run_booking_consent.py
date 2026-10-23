"""Record the photo/video/data consent a runner agreed to when booking.

Revision ID: f1a2b3c4d5e6
Revises: e0f1a2b3c4d5
Create Date: 2026-10-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f1a2b3c4d5e6"
down_revision: str | None = "e0f1a2b3c4d5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "run_bookings",
        sa.Column("consent_version", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "run_bookings",
        sa.Column("consent_given_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("run_bookings", "consent_given_at")
    op.drop_column("run_bookings", "consent_version")
