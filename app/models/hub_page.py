"""
HubPage ORM model: the public page a hub's coordinators edit themselves.

The `hubs` table is filled from the WordPress export, so the page lives in its
own table, one row per hub. Text, lists, images and links sit in one JSONB
`content` column, checked by ``app.modules.hubs.schemas.HubPageContent`` on
every write. Counts, runs, people and stories are not stored here: the public
endpoint reads them live from the platform.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, ForeignKey, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.hub import Hub
    from app.models.user import User


class HubPage(TimestampMixin, Base):
    __tablename__ = "hub_pages"

    hub_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("hubs._id", ondelete="CASCADE"),
        primary_key=True,
    )
    #: URL key the website uses, e.g. "addis-ababa" for /hubs/addis_ababa_hub.
    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    content: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    is_published: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    updated_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("user_profiles.id", ondelete="SET NULL"),
        nullable=True,
    )

    hub: Mapped[Hub] = relationship()
    updated_by: Mapped[User | None] = relationship(foreign_keys=[updated_by_id])
