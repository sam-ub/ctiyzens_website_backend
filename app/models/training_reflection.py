"""Anonymous answers to the training day's Shared Reflections wheel.

No login: each browser keeps a random ``client_id`` so a person can come back
and change their own answers instead of adding a second row.
"""

from __future__ import annotations

from sqlalchemy import Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import TimestampMixin


class TrainingReflection(TimestampMixin, Base):
    __tablename__ = "training_reflections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    #: Statement key ("s0".."s11") -> score 0-10. Unanswered statements are left out.
    scores: Mapped[dict[str, int]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    stood_out: Mapped[str | None] = mapped_column(Text)
    healthier: Mapped[str | None] = mapped_column(Text)
