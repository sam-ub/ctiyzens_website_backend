"""Add photo-first Lived Experience stories without comments.

Revision ID: 7b6c5d4e3f2a
Revises: e9f0a1b2c3d4
Create Date: 2026-09-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b6c5d4e3f2a"
down_revision: str | None = "e9f0a1b2c3d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "lived_experience_stories",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("slug", sa.String(140), nullable=False, unique=True),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("location", sa.String(120)),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("user_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="published"),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("photo_consent_confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('pending', 'published', 'rejected')", name="ck_lived_experience_stories_lived_experience_status"),
    )
    op.create_index("ix_lived_experience_stories_author_id", "lived_experience_stories", ["author_id"])
    op.create_index("ix_lived_experience_stories_status", "lived_experience_stories", ["status"])
    op.create_table(
        "lived_experience_photos",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("story_id", sa.Integer(), sa.ForeignKey("lived_experience_stories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("object_key", sa.String(512), nullable=False),
        sa.Column("alt_text", sa.String(240), nullable=False),
        sa.Column("caption", sa.String(240)),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.UniqueConstraint("story_id", "position", name="uq_lived_experience_photo_position"),
    )
    op.create_index("ix_lived_experience_photos_story_id", "lived_experience_photos", ["story_id"])


def downgrade() -> None:
    op.drop_index("ix_lived_experience_photos_story_id", table_name="lived_experience_photos")
    op.drop_table("lived_experience_photos")
    op.drop_index("ix_lived_experience_stories_status", table_name="lived_experience_stories")
    op.drop_index("ix_lived_experience_stories_author_id", table_name="lived_experience_stories")
    op.drop_table("lived_experience_stories")
