"""Add profile media and hub details.

Revision ID: f0a1b2c3d4e5
Revises: e9f0a1b2c3d4
Create Date: 2026-09-24
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f0a1b2c3d4e5"
down_revision: str | None = "e9f0a1b2c3d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_profiles",
        sa.Column("profile_photo_url", sa.String(length=2048), nullable=True),
    )
    op.add_column(
        "hubs",
        sa.Column("hosting_organisation", sa.String(length=255), nullable=True),
    )
    op.execute(
        "CREATE SEQUENCE IF NOT EXISTS hubs__id_seq OWNED BY hubs._id"
    )
    op.execute(
        "SELECT setval("
        "'hubs__id_seq', "
        "COALESCE((SELECT MAX(_id) FROM hubs), 0) + 1, "
        "false"
        ")"
    )
    op.execute(
        "ALTER TABLE hubs "
        "ALTER COLUMN _id SET DEFAULT nextval('hubs__id_seq')"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE hubs ALTER COLUMN _id DROP DEFAULT")
    op.execute("DROP SEQUENCE IF EXISTS hubs__id_seq")
    op.drop_column("hubs", "hosting_organisation")
    op.drop_column("user_profiles", "profile_photo_url")
