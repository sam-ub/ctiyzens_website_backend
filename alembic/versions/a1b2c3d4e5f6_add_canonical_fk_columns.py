"""Add hubs.country

Revision ID: a1b2c3d4e5f6
Revises: 33965a40a8ad
Create Date: 2026-08-27

Schema only. Stop here, fill hubs.country by hand, then
`alembic upgrade head` for the FK columns + backfill.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, None] = "33965a40a8ad"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("hubs", sa.Column("country", sa.String(length=100), nullable=True))


def downgrade() -> None:
    op.drop_column("hubs", "country")
