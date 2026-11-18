"""Blog posts written by Cityzens and reviewed before they go public.

Lifecycle (rules live in app.modules.blog.service):

    draft --submit--> review --approve---------> published
      ^                 |   +--request changes--> changes  --submit--> review
      +----withdraw-----+   +--decline----------> declined --submit--> review

Status and category are stored as plain strings (not Postgres enums), like
run_story_photos.slot, so adding a value later needs no migration.
"""

from __future__ import annotations

import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.hub import Hub
    from app.models.run import Run
    from app.models.user import User


class BlogStatus(StrEnum):
    DRAFT = "draft"
    REVIEW = "review"
    CHANGES = "changes"
    PUBLISHED = "published"
    DECLINED = "declined"


class BlogCategory(StrEnum):
    """Stable keys; the web app owns the display labels and translations."""

    LIVED_EXPERIENCE = "lived_experience"
    CITIZEN_SCIENCE = "citizen_science"
    FIELD_NOTES = "field_notes"
    HUBS = "hubs"
    CLIMATE = "climate"


class BlogPost(TimestampMixin, Base):
    __tablename__ = "blog_posts"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_blog_posts_slug"),
        Index("ix_blog_posts_status_published", "status", "published_at"),
        Index("ix_blog_posts_author_updated", "author_id", "updated_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(100), nullable=False)

    title: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    # Card and link-preview text, built from the opening words of the body on
    # every save (writers don't fill it in).
    summary: Mapped[str] = mapped_column(String(160), nullable=False, server_default="")
    # Plain text with a small markdown subset (## heading, > quote, - list,
    # 1. numbered list, ![caption](src), [link](https://...), **bold**,
    # *italic*). Never HTML.
    body: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    cover_url: Mapped[str | None] = mapped_column(String(2048))
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=BlogCategory.LIVED_EXPERIENCE.value
    )
    tags: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )

    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=BlogStatus.DRAFT.value
    )

    # SET NULL keeps a published story online if its writer's account goes.
    author_id: Mapped[int | None] = mapped_column(
        ForeignKey("user_profiles.id", ondelete="SET NULL")
    )
    # Taken from the writer's profile when the post is created. NULL means
    # a network-wide post (e.g. from the comms team).
    hub_id: Mapped[int | None] = mapped_column(
        ForeignKey("hubs._id", ondelete="SET NULL"), index=True
    )
    # Optional run the post is about: adds the "From the run" card.
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("runs._id", ondelete="SET NULL")
    )

    submitted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    # When the writer last confirmed photo consent and no personal details.
    consent_confirmed_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    reviewed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    reviewer_id: Mapped[int | None] = mapped_column(
        ForeignKey("user_profiles.id", ondelete="SET NULL")
    )
    # Why changes were requested or the post was declined.
    review_note: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))

    read_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # The public blog's hero post. At most one is featured at a time.
    featured: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))

    author: Mapped[User | None] = relationship(foreign_keys=[author_id])
    reviewer: Mapped[User | None] = relationship(foreign_keys=[reviewer_id])
    hub: Mapped[Hub | None] = relationship()
    run: Mapped[Run | None] = relationship()
