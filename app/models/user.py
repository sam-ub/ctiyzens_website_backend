"""
User ORM model — maps to the existing `user_profiles` table, already live in
the `ub` database (originally populated via ub-backend / the WordPress
site). This backend is now the source of truth for authentication, so this
model also carries the new auth columns (password_hash, google_sub,
is_active, is_verified, last_login_at) added directly onto this table.

Reflected from the real RDS schema via sqlacodegen — see the one-off
UrbanBetter/generate_models.py + reflected_models.py for the raw dump the
pre-existing columns were cleaned up from.

IMPORTANT — not applied to the live DB yet: the auth columns below don't
exist on the real `user_profiles` table yet. This model describes the
*target* shape; an Alembic migration (ADD COLUMN, all nullable/defaulted so
existing rows stay valid) still needs to be generated and run before
app.modules.auth can actually use them. Do not run that migration against
the live RDS instance without a deliberate go-ahead.

`UserSubscriptions` is a separate table, not modeled here yet.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.hub import Hub
    from app.models.notification import Notification
    from app.models.project import Project
    from app.models.run import Run, RunBooking


class Role(StrEnum):
    """The 7 platform roles. Lives here (not in app.modules.rbac) because
    it's now a real column type on User — models shouldn't depend on
    modules, so app.modules.rbac.permissions imports this instead of
    defining its own copy."""

    ADMIN = "admin"
    HUB_SUPERVISOR = "hub_supervisor"
    COMMS = "comms"
    HUB_COORDINATOR = "hub_coordinator"
    RUN_LEADER = "run_leader"
    RUN_TRACKER = "run_tracker"
    RUNNER = "runner"


class User(TimestampMixin, Base):
    __tablename__ = "user_profiles"
    __table_args__ = (
        UniqueConstraint("email", name="user_profiles_email_key"),
        Index("user_profiles_email_idx", "email", unique=True),
        UniqueConstraint("google_sub", name="uq_user_profiles_google_sub"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    sex: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'unknown'::text")
    )
    work_sector: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'unspecified'::text")
    )

    # Filled in via a later "complete your profile" endpoint, not at
    # registration — genuinely empty (NULL) until then, not defaulted.
    whatsapp_number: Mapped[Optional[str]] = mapped_column(String(20))
    short_bio: Mapped[Optional[str]] = mapped_column(Text)
    age_range: Mapped[Optional[str]] = mapped_column(String(50))
    user_location_country: Mapped[Optional[str]] = mapped_column(String(100))
    chosen_cityzens_hub: Mapped[Optional[str]] = mapped_column(String(100))
    # Canonical hub membership. chosen_cityzens_hub stays as the WordPress
    # name string; this is the real FK the app should join on.
    hub_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("hubs._id", use_alter=True, name="fk_user_profiles_hub_id_hubs"),
        nullable=True,
        index=True,
    )
    user_location_city: Mapped[Optional[str]] = mapped_column(String(100))
    if_work_selected_other: Mapped[Optional[str]] = mapped_column(Text)

    # Legacy bytea photo storage — new uploads should go through
    # app.modules.media (S3) instead; keep for reading old rows.
    profile_photo: Mapped[Optional[bytes]] = mapped_column(LargeBinary)
    profile_photo_url: Mapped[Optional[str]] = mapped_column(String(2048))

    # Loose link to a WordPress user id — not a real FK in the live schema.
    user_id: Mapped[Optional[int]] = mapped_column(Integer)

    # --- Auth columns (NEW — not yet on the live table, see module docstring) ---

    # Null for users who only ever sign in via Google.
    password_hash: Mapped[Optional[str]] = mapped_column(String(255))

    # Google's stable per-account id ("sub" claim). Null for password-only users.
    google_sub: Mapped[Optional[str]] = mapped_column(String(255))

    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    is_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # --- Role (NEW — not yet on the live table, see module docstring) ---

    # Single primary/administrative role, assigned "runner" on registration.
    # native_enum=False -> stored as VARCHAR + CHECK constraint rather than
    # a Postgres ENUM TYPE, so adding a role later is a plain column change,
    # not an ALTER TYPE.
    role: Mapped[Role] = mapped_column(
        Enum(
            Role,
            values_callable=lambda cls: [m.value for m in cls],
            native_enum=False,
            length=20,
            name="user_role",
        ),
        nullable=False,
        server_default=Role.RUNNER.value,
    )

    # Independent field-capability flags — e.g. a run_leader can also be a
    # runner and a run_tracker at the same time; these aren't mutually
    # exclusive with each other or with `role`.
    runner: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    run_tracker: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    run_leader: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )

    hub: Mapped[Optional[Hub]] = relationship(
        back_populates="members",
        foreign_keys=[hub_id],
    )
    coordinated_hubs: Mapped[list[Hub]] = relationship(
        back_populates="coordinator",
        foreign_keys="Hub.coordinator_id",
    )
    run_bookings: Mapped[list[RunBooking]] = relationship(back_populates="runner")
    organised_runs: Mapped[list[Run]] = relationship(
        back_populates="organiser",
        foreign_keys="Run.organiser_id",
    )
    created_projects: Mapped[list[Project]] = relationship(back_populates="created_by")
    notifications: Mapped[list[Notification]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )

    # created_at / updated_at come from TimestampMixin.


# TODO: `alembic revision --autogenerate` for this will currently also try
# to touch every other unmapped table (run/hub models are still stubs), so
# hold off generating/running the real migration until those are filled in
# too — otherwise the diff will include spurious DROPs for tables we simply
# haven't modeled yet.
