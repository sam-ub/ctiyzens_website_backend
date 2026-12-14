"""Insight briefs: PDFs a hub publishes about its activations.

Each brief belongs to one hub and is shown on that hub's public page. Admins
upload the PDF straight to S3 and this row records where it is.
"""

from __future__ import annotations

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import TimestampMixin


class InsightBrief(TimestampMixin, Base):
    __tablename__ = "insight_briefs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hub_id: Mapped[int] = mapped_column(
        ForeignKey("hubs._id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    #: S3 key under ``<root>/insight-briefs/<hub_id>/``.
    file_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    #: The name of the file the admin uploaded, shown in the dashboard.
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    uploaded_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("user_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )
