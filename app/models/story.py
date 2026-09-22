"""Photo-first Lived Experience stories. Comments are intentionally absent."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.user import User


class Story(TimestampMixin, Base):
    __tablename__ = "lived_experience_stories"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'published', 'rejected')",
            name="lived_experience_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(140), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    location: Mapped[str | None] = mapped_column(String(120))
    author_id: Mapped[int] = mapped_column(
        ForeignKey("user_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="published", server_default="published", index=True
    )
    published_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    photo_consent_confirmed_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    author: Mapped[User] = relationship()
    photos: Mapped[list[StoryPhoto]] = relationship(
        back_populates="story", cascade="all, delete-orphan", order_by="StoryPhoto.position"
    )


class StoryPhoto(Base):
    __tablename__ = "lived_experience_photos"
    __table_args__ = (
        UniqueConstraint("story_id", "position", name="uq_lived_experience_photo_position"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    story_id: Mapped[int] = mapped_column(
        ForeignKey("lived_experience_stories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    alt_text: Mapped[str] = mapped_column(String(240), nullable=False)
    caption: Mapped[str | None] = mapped_column(String(240))
    position: Mapped[int] = mapped_column(Integer, nullable=False)

    story: Mapped[Story] = relationship(back_populates="photos")
