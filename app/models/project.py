"""Projects, their hubs, stages, stage pictures, and selected partners.

Partners live in their own catalog. A project only stores which of those
partners it uses. Project activations are runs, created in the run workflow
with an optional ``project_id``. Loading a project includes every run whose
``project_id`` points at it.
"""

from __future__ import annotations

import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    Enum,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.hub import Hub
    from app.models.run import Run
    from app.models.user import User


class ProjectStatus(StrEnum):
    DRAFT = "draft"
    UPCOMING = "upcoming"
    LIVE = "live"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class ProjectStageStatus(StrEnum):
    UPCOMING = "upcoming"
    LIVE = "live"
    COMPLETED = "completed"


project_hubs = Table(
    "project_hubs",
    Base.metadata,
    Column(
        "project_id",
        ForeignKey("projects.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("hub_id", ForeignKey("hubs._id"), primary_key=True, index=True),
)


class Project(TimestampMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'upcoming', 'live', 'completed', 'cancelled')",
            name="status",
        ),
        CheckConstraint("end_date >= start_date", name="period"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    objectives: Mapped[list[str] | None] = mapped_column(JSONB)
    start_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    end_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    status: Mapped[ProjectStatus] = mapped_column(
        Enum(
            ProjectStatus,
            values_callable=lambda cls: [member.value for member in cls],
            native_enum=False,
            length=20,
            name="project_status",
        ),
        nullable=False,
        default=ProjectStatus.DRAFT,
        server_default=ProjectStatus.DRAFT.value,
        index=True,
    )
    created_by_id: Mapped[int] = mapped_column(
        ForeignKey("user_profiles.id"),
        nullable=False,
        index=True,
    )

    created_by: Mapped[User] = relationship(back_populates="created_projects")
    hubs: Mapped[list[Hub]] = relationship(
        secondary=project_hubs,
        back_populates="projects",
        order_by="Hub.id",
    )
    stages: Mapped[list[ProjectStage]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ProjectStage.position",
    )
    partners: Mapped[list[ProjectPartner]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ProjectPartner.id",
    )
    activations: Mapped[list[Run]] = relationship(
        back_populates="project",
        foreign_keys="Run.project_id",
        order_by="Run.id",
    )


class ProjectStage(Base):
    __tablename__ = "project_stages"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "position", name="uq_project_stages_project_position"
        ),
        CheckConstraint(
            "status IN ('upcoming', 'live', 'completed')",
            name="status",
        ),
        CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
            name="period",
        ),
        CheckConstraint(
            "participant_count IS NULL OR participant_count >= 0",
            name="participant_count_non_negative",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[ProjectStageStatus] = mapped_column(
        Enum(
            ProjectStageStatus,
            values_callable=lambda cls: [member.value for member in cls],
            native_enum=False,
            length=20,
            name="project_stage_status",
        ),
        nullable=False,
        default=ProjectStageStatus.UPCOMING,
        server_default=ProjectStageStatus.UPCOMING.value,
    )
    start_date: Mapped[datetime.date | None] = mapped_column(Date)
    end_date: Mapped[datetime.date | None] = mapped_column(Date)
    participant_count: Mapped[int | None] = mapped_column(Integer)
    report_url: Mapped[str | None] = mapped_column(Text)
    report_filename: Mapped[str | None] = mapped_column(String(255))

    project: Mapped[Project] = relationship(back_populates="stages")
    pictures: Mapped[list[ProjectStagePicture]] = relationship(
        back_populates="stage",
        cascade="all, delete-orphan",
        order_by="ProjectStagePicture.position",
    )


class ProjectStagePicture(Base):
    __tablename__ = "project_stage_pictures"
    __table_args__ = (
        UniqueConstraint(
            "stage_id",
            "position",
            name="uq_project_stage_pictures_stage_position",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stage_id: Mapped[int] = mapped_column(
        ForeignKey("project_stages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    alt_text: Mapped[str | None] = mapped_column(String(255))
    caption: Mapped[str | None] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer, nullable=False)

    stage: Mapped[ProjectStage] = relationship(back_populates="pictures")


class Partner(TimestampMixin, Base):
    """An organisation shown on the homepage and selectable on a project."""

    __tablename__ = "partners"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    website_url: Mapped[str | None] = mapped_column(Text)
    logo_url: Mapped[str | None] = mapped_column(Text)

    project_links: Mapped[list[ProjectPartner]] = relationship(
        back_populates="partner",
        passive_deletes=True,
    )


class ProjectPartner(Base):
    __tablename__ = "project_partners"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "partner_id",
            name="uq_project_partners_project_partner",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    partner_id: Mapped[int] = mapped_column(
        ForeignKey("partners.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    project: Mapped[Project] = relationship(back_populates="partners")
    partner: Mapped[Partner] = relationship(back_populates="project_links")
