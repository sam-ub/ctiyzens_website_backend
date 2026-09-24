"""
Hub ORM model — maps to the existing `hubs` table in the `ub` database,
populated from the WordPress site via ub-data-pipelines.

Columns reflected from the live RDS schema. The `_id` primary key is exposed
as `id` on the Python side (the DB column name is unchanged): Pydantic treats
leading-underscore names as private attributes, so an `_id` field would
silently disappear from any response schema built off this model.

WordPress columns are left as-is. New integer FKs (coordinator_id) sit
alongside them for the app to join on.
"""
from __future__ import annotations

import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.aircast import AircastDevice
    from app.models.project import Project
    from app.models.run import Run
    from app.models.user import User


class Hub(Base):
    __tablename__ = "hubs"

    id: Mapped[int] = mapped_column(
        "_id", Integer, primary_key=True, autoincrement=True
    )

    hub_name: Mapped[Optional[str]] = mapped_column(String(255))
    hub_city: Mapped[Optional[str]] = mapped_column(String(255))
    # New — not in the WordPress export. Fill by hand, then user.hub_id
    # backfill matches user_location_country to this value.
    country: Mapped[Optional[str]] = mapped_column(String(100))
    hub_address: Mapped[Optional[str]] = mapped_column(String(255))
    hub_image: Mapped[Optional[str]] = mapped_column(String(255))
    located_at: Mapped[Optional[str]] = mapped_column(String(255))
    hosting_organisation: Mapped[Optional[str]] = mapped_column(String(255))
    hosting_organisation_url: Mapped[Optional[str]] = mapped_column(String(255))

    hub_coordinator_first_name: Mapped[Optional[str]] = mapped_column(String(255))
    hub_coordinator_last_name: Mapped[Optional[str]] = mapped_column(String(255))
    hub_coordinator_email_address: Mapped[Optional[str]] = mapped_column(String(255))
    hub_coordinator_user_id: Mapped[Optional[int]] = mapped_column(Integer)

    # Canonical coordinator. hub_coordinator_user_id stays as the WordPress
    # value (including -1 placeholders); this is the real FK.
    coordinator_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("user_profiles.id"),
        nullable=True,
        index=True,
    )

    # WordPress/CCT bookkeeping carried over from the source site.
    cct_status: Mapped[Optional[str]] = mapped_column(String(255))
    cct_author_id: Mapped[Optional[int]] = mapped_column(Integer)
    cct_created: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    cct_modified: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    cct_slug: Mapped[Optional[str]] = mapped_column(String(255))

    coordinator: Mapped[Optional[User]] = relationship(
        back_populates="coordinated_hubs",
        foreign_keys=[coordinator_id],
    )
    members: Mapped[list[User]] = relationship(
        back_populates="hub",
        foreign_keys="User.hub_id",
    )
    runs: Mapped[list[Run]] = relationship(back_populates="hub")
    aircast_devices: Mapped[list[AircastDevice]] = relationship(
        back_populates="hub",
        foreign_keys="AircastDevice.hub_id",
    )
    projects: Mapped[list[Project]] = relationship(
        secondary="project_hubs",
        back_populates="hubs",
    )
