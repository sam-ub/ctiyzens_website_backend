"""Add hub_pages: the public page each hub's coordinators edit.

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-11-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e6f7a8b9c0d1"
down_revision: str | None = "d5e6f7a8b9c0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The app's startup create_all() may have made it already.
    if sa.inspect(op.get_bind()).has_table("hub_pages"):
        return
    op.create_table(
        "hub_pages",
        sa.Column("hub_id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column(
            "content",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "is_published",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("updated_by_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["hub_id"], ["hubs._id"], name="fk_hub_pages_hub_id_hubs", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["user_profiles.id"],
            name="fk_hub_pages_updated_by_id_user_profiles",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("hub_id", name="pk_hub_pages"),
        sa.UniqueConstraint("slug", name="uq_hub_pages_slug"),
    )


def downgrade() -> None:
    op.drop_table("hub_pages")
