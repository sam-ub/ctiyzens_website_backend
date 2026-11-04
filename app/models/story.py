"""Photos a hub coordinator uploads for a run's lived-experience story map.

Each photo fills one slot in the story:

- ``start_group``: the group before the run (compulsory, pinned to the start).
- ``process``: the data collection on the day (optional, captioned).
- ``end_group``: the group at the finish (compulsory, pinned to the finish).

The story map opens once both compulsory slots have at least one photo and
the run has a GPS track.
"""

from __future__ import annotations

import datetime
import enum
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class StorySlot(str, enum.Enum):
    START_GROUP = "start_group"
    PROCESS = "process"
    END_GROUP = "end_group"


#: Slots that must hold a photo before the story map opens.
REQUIRED_STORY_SLOTS: tuple[StorySlot, ...] = (StorySlot.START_GROUP, StorySlot.END_GROUP)


class RunStoryPhoto(Base):
    __tablename__ = "run_story_photos"
    __table_args__ = (Index("ix_run_story_photos_run_slot", "run_id", "slot"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("runs._id", ondelete="CASCADE"),
        nullable=False,
    )
    # Stored as plain text (not a Postgres enum) so a new slot needs no migration.
    slot: Mapped[str] = mapped_column(String(32), nullable=False)
    caption: Mapped[Optional[str]] = mapped_column(Text)
    image_url: Mapped[str] = mapped_column(Text, nullable=False)
    object_key: Mapped[str] = mapped_column(Text, nullable=False)
    uploaded_by_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("user_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
