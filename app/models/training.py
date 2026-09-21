"""Persistent lesson and quiz progress for the training portal."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import TimestampMixin


class TrainingProgress(TimestampMixin, Base):
    __tablename__ = "training_progress"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "item_id",
            name="uq_training_progress_user_item",
        ),
        CheckConstraint(
            "item_kind IN ('lesson', 'quiz')",
            name="ck_training_progress_item_kind",
        ),
        CheckConstraint(
            "score IS NULL OR score >= 0",
            name="ck_training_progress_score_nonnegative",
        ),
        CheckConstraint(
            "total IS NULL OR total > 0",
            name="ck_training_progress_total_positive",
        ),
        CheckConstraint(
            "score IS NULL OR total IS NULL OR score <= total",
            name="ck_training_progress_score_lte_total",
        ),
        Index("ix_training_progress_user_id", "user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    item_id: Mapped[str] = mapped_column(String(64), nullable=False)
    item_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    score: Mapped[int | None] = mapped_column(Integer)
    total: Mapped[int | None] = mapped_column(Integer)
    passed: Mapped[bool | None] = mapped_column(Boolean)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
