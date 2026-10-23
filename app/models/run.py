"""
Run and RunBooking ORM models — map to the existing `runs` and
`run_bookings` tables in the `ub` database, populated from the WordPress
site via ub-data-pipelines.

Columns reflected from the live RDS schema. The `_id` primary keys are
exposed as `id` on the Python side (the DB column names are unchanged):
Pydantic treats leading-underscore names as private attributes, so an `_id`
field would silently disappear from any response schema built off these
models.

WordPress columns are left as-is (`hub_id` as Text, `run_post_id`,
`runner_user_id`, denormalized names). New integer FKs sit alongside them
for the app to join on.
"""
from __future__ import annotations

import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.aircast import AircastDevice, AircastSession
    from app.models.hub import Hub
    from app.models.project import Project
    from app.models.spotteron import SpotteronApi
    from app.models.user import User


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column("_id", Integer, primary_key=True, autoincrement=True)

    run_name: Mapped[Optional[str]] = mapped_column(Text)
    public_slug: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        unique=True,
        index=True,
        server_default=text("'run-' || substr(md5(random()::text), 1, 12)"),
    )
    run_description: Mapped[Optional[str]] = mapped_column(Text)
    run_distance: Mapped[Optional[float]] = mapped_column(Double(53))
    run_image: Mapped[Optional[str]] = mapped_column(Text)
    run_app_info: Mapped[Optional[str]] = mapped_column(Text)

    date: Mapped[Optional[datetime.date]] = mapped_column(Date)
    starting_time: Mapped[Optional[datetime.time]] = mapped_column(Time)

    starting_location: Mapped[Optional[str]] = mapped_column(Text)
    starting_address: Mapped[Optional[str]] = mapped_column(Text)
    end_address: Mapped[Optional[str]] = mapped_column(Text)
    route: Mapped[Optional[str]] = mapped_column(Text)
    city: Mapped[Optional[str]] = mapped_column(String(255))
    country: Mapped[Optional[str]] = mapped_column(String(255))

    # Text in the live schema, despite hubs._id being an Integer. Kept as-is.
    hub_id: Mapped[Optional[str]] = mapped_column(Text)
    # Canonical hub. Named hub_ref_id because hub_id is already the WP text column.
    hub_ref_id: Mapped[Optional[int]] = mapped_column(ForeignKey("hubs._id"), nullable=True, index=True)

    organiser_email_address: Mapped[Optional[str]] = mapped_column(String(255))
    # Canonical organiser. organiser_email_address stays as the WordPress
    # email string; this is the real FK the app should join on.
    organiser_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("user_profiles.id"),
        nullable=True,
        index=True,
    )
    # Optional link to a project. Null when the run is not part of one.
    # Project details load these rows; project creation does not insert them.
    project_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    whatsapp_group_chat_link: Mapped[Optional[str]] = mapped_column(Text)

    # WordPress/CCT bookkeeping carried over from the source site.
    cct_status: Mapped[Optional[str]] = mapped_column(String(255))
    cct_author_id: Mapped[Optional[int]] = mapped_column(Integer)
    cct_created: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    cct_modified: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    cct_single_post_id: Mapped[Optional[int]] = mapped_column(Integer)
    cct_slug: Mapped[Optional[str]] = mapped_column(Text)
    # Spotteron activity created when this run is first published.
    spotteron_activity_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
        unique=True,
        index=True,
    )

    hub: Mapped[Optional[Hub]] = relationship(back_populates="runs", foreign_keys=[hub_ref_id])
    organiser: Mapped[Optional[User]] = relationship(
        back_populates="organised_runs",
        foreign_keys=[organiser_id],
    )
    project: Mapped[Optional[Project]] = relationship(
        back_populates="activations",
        foreign_keys=[project_id],
    )
    bookings: Mapped[list[RunBooking]] = relationship(back_populates="run")
    invitations: Mapped[list[RunInvitation]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )
    sensor_assignments: Mapped[list[RunSensorAssignment]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )
    aircast_sessions: Mapped[list[AircastSession]] = relationship(
        back_populates="run",
        foreign_keys="AircastSession.run_id",
    )
    spotteron_observations: Mapped[list[SpotteronApi]] = relationship(
        back_populates="run",
        foreign_keys="SpotteronApi.run_id",
    )


class RunSensorAssignment(Base):
    """An Airbeam reserved for a run during planning."""

    __tablename__ = "run_sensor_assignments"
    __table_args__ = (
        PrimaryKeyConstraint("run_id", "sensor_package_name"),
    )

    run_id: Mapped[int] = mapped_column(
        ForeignKey("runs._id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sensor_package_name: Mapped[str] = mapped_column(
        ForeignKey("aircast_devices.sensor_package_name"),
        nullable=False,
        index=True,
    )
    assigned_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    run: Mapped[Run] = relationship(back_populates="sensor_assignments")
    device: Mapped[AircastDevice] = relationship(back_populates="run_assignments")


class RunBooking(Base):
    __tablename__ = "run_bookings"
    __table_args__ = (
        UniqueConstraint("runner_user_id", "run_post_id", name="unique_booking_combination"),
        Index(
            "uq_run_bookings_run_runner",
            "run_id",
            "runner_id",
            unique=True,
            postgresql_where=text("run_id IS NOT NULL AND runner_id IS NOT NULL"),
        ),
        Index(
            "uq_run_bookings_run_guest_email",
            "run_id",
            text("lower(email_address)"),
            unique=True,
            postgresql_where=text(
                "run_id IS NOT NULL AND runner_id IS NULL AND email_address IS NOT NULL"
            ),
        ),
    )

    id: Mapped[int] = mapped_column("_id", Integer, primary_key=True, autoincrement=True)

    run_name: Mapped[Optional[str]] = mapped_column(String(255))
    run_post_id: Mapped[Optional[int]] = mapped_column(Integer)
    run_url: Mapped[Optional[str]] = mapped_column(String(255))

    runner_user_id: Mapped[Optional[int]] = mapped_column(Integer)
    runner_first_name: Mapped[Optional[str]] = mapped_column(String(255))
    runner_last_name: Mapped[Optional[str]] = mapped_column(String(255))
    runner_photo: Mapped[Optional[str]] = mapped_column(String(255))
    runner_shirt_size: Mapped[Optional[str]] = mapped_column(String(10))
    email_address: Mapped[Optional[str]] = mapped_column(String(255))
    whatsapp_number: Mapped[Optional[str]] = mapped_column(String(255))

    run_leader_user_id: Mapped[Optional[int]] = mapped_column(Integer)
    run_leader_email_address: Mapped[Optional[str]] = mapped_column(String(255))

    # Canonical FKs. WP columns above stay untouched.
    run_id: Mapped[Optional[int]] = mapped_column(ForeignKey("runs._id"), nullable=True, index=True)
    runner_id: Mapped[Optional[int]] = mapped_column(ForeignKey("user_profiles.id"), nullable=True, index=True)

    # Photo/video/data consent the runner agreed to when booking. Null for
    # bookings made before consent was required, or added by an organiser.
    consent_version: Mapped[Optional[str]] = mapped_column(String(32))
    consent_given_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(timezone=True))

    # WordPress/CCT bookkeeping carried over from the source site.
    cct_status: Mapped[Optional[str]] = mapped_column(String(255))
    cct_author_id: Mapped[Optional[int]] = mapped_column(Integer)
    cct_created: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    cct_modified: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime)
    cct_slug: Mapped[Optional[str]] = mapped_column(String(255))

    run: Mapped[Optional[Run]] = relationship(back_populates="bookings", foreign_keys=[run_id])
    runner: Mapped[Optional[User]] = relationship(back_populates="run_bookings", foreign_keys=[runner_id])


class RunInvitation(Base):
    """One-time invitation for an email address that has no user account."""

    __tablename__ = "run_invitations"
    __table_args__ = (
        UniqueConstraint("token", name="uq_run_invitations_token"),
        UniqueConstraint("run_id", "email_normalized", name="uq_run_invitations_run_email"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("runs._id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    email_normalized: Mapped[str] = mapped_column(String(255), nullable=False)
    token: Mapped[str] = mapped_column(String(128), nullable=False)
    expires_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    used_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[int] = mapped_column(
        ForeignKey("user_profiles.id"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    is_revoked: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
    )

    run: Mapped[Run] = relationship(back_populates="invitations")
