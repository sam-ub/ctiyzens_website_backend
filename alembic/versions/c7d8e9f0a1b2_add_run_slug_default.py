"""Give external run imports a collision-resistant fallback slug.

Revision ID: c7d8e9f0a1b2
Revises: b6c7d8e9f0a1
Create Date: 2026-09-20
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c7d8e9f0a1b2"
down_revision: str | None = "b6c7d8e9f0a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "runs",
        "public_slug",
        server_default=sa.text("'run-' || substr(md5(random()::text), 1, 12)"),
    )


def downgrade() -> None:
    op.alter_column("runs", "public_slug", server_default=None)
