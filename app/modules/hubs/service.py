"""
Business logic for the hubs module.
"""

import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import PermissionDeniedError
from app.models.aircast import AircastSessionMeasurement
from app.models.hub import Hub
from app.models.run import Run
from app.models.user import Role, User
from app.modules.hubs.schemas import (
    HubCreate,
    HubOut,
    NetworkSummaryOut,
    PublicImpactOut,
    RoleCounts,
)

PUBLISHED_STATUSES = ("publish", "published", "approved")


def _hub_out(hub: Hub, members: RoleCounts) -> HubOut:
    # Build HubOut by field. Hub.members is a User relationship, so
    # model_validate(hub) would lazy-load it and collide with RoleCounts.
    return HubOut(
        id=hub.id,
        hub_name=hub.hub_name,
        hub_city=hub.hub_city,
        country=hub.country,
        hub_address=hub.hub_address,
        hub_image=hub.hub_image,
        located_at=hub.located_at,
        hosting_organisation=hub.hosting_organisation,
        members=members,
    )


async def list_hubs(
    db: AsyncSession,
    user: User | None = None,
) -> list[HubOut]:
    result = await db.execute(
        select(Hub)
        .where(Hub.cct_status.in_(PUBLISHED_STATUSES))
        .order_by(Hub.hub_name.asc().nulls_last(), Hub.id)
    )
    hubs = list(result.scalars().all())
    can_view_counts = user is not None and user.role in {
        Role.ADMIN,
        Role.HUB_SUPERVISOR,
    }
    counts = await _role_counts_by_hub(db) if can_view_counts else {}
    return [_hub_out(hub, counts.get(hub.id, RoleCounts())) for hub in hubs]


def _counts_from_row(row) -> RoleCounts:
    return RoleCounts(
        total=int(row.total),
        runners=int(row.runners),
        run_trackers=int(row.run_trackers),
        run_leaders=int(row.run_leaders),
        hub_coordinators=int(row.hub_coordinators),
        supervisors=int(row.supervisors),
        admins=int(row.admins),
    )


def _role_count_columns():
    return (
        func.count(User.id).label("total"),
        func.count(User.id).filter(User.role == Role.RUNNER).label("runners"),
        func.count(User.id)
        .filter(User.role == Role.RUN_TRACKER)
        .label("run_trackers"),
        func.count(User.id)
        .filter(User.role == Role.RUN_LEADER)
        .label("run_leaders"),
        func.count(User.id)
        .filter(User.role == Role.HUB_COORDINATOR)
        .label("hub_coordinators"),
        func.count(User.id)
        .filter(User.role == Role.HUB_SUPERVISOR)
        .label("supervisors"),
        func.count(User.id).filter(User.role == Role.ADMIN).label("admins"),
    )


async def _role_counts_by_hub(db: AsyncSession) -> dict[int, RoleCounts]:
    result = await db.execute(
        select(User.hub_id, *_role_count_columns())
        .where(User.is_active.is_(True), User.hub_id.is_not(None))
        .group_by(User.hub_id)
    )
    return {int(row.hub_id): _counts_from_row(row) for row in result}


async def network_summary(db: AsyncSession, user: User) -> NetworkSummaryOut:
    if user.role not in {Role.ADMIN, Role.HUB_SUPERVISOR}:
        raise PermissionDeniedError()
    row = (
        await db.execute(
            select(*_role_count_columns()).where(User.is_active.is_(True))
        )
    ).one()
    hubs = await db.scalar(
        select(func.count(Hub.id)).where(Hub.cct_status.in_(PUBLISHED_STATUSES))
    )
    return NetworkSummaryOut(
        **_counts_from_row(row).model_dump(),
        hubs=int(hubs or 0),
    )


async def _count(db: AsyncSession, statement) -> int:
    return int(await db.scalar(statement) or 0)


#: hub_city values of the "No Hub in my city" stand-in rows (see fk_backfill).
PLACEHOLDER_HUB_CITIES = ("none", "null", "other")


def _is_real_hub():
    city = func.lower(func.trim(Hub.hub_city))
    return city.is_not(None) & (city != "") & city.not_in(PLACEHOLDER_HUB_CITIES)


async def public_impact(db: AsyncSession) -> PublicImpactOut:
    """Totals for the public homepage. Counts whole tables, not a user's view.

    The "No Hub in my city" placeholder is not a hub, so it is left out of the
    hub and country counts.
    """
    country = func.nullif(func.trim(Hub.country), "")
    return PublicImpactOut(
        air_quality_readings=await _count(
            db, select(func.count()).select_from(AircastSessionMeasurement)
        ),
        registered_users=await _count(db, select(func.count()).select_from(User)),
        runs=await _count(db, select(func.count()).select_from(Run)),
        hubs=await _count(db, select(func.count()).select_from(Hub).where(_is_real_hub())),
        countries=await _count(
            db,
            select(func.count(func.distinct(func.lower(country)))).where(
                country.is_not(None), _is_real_hub()
            ),
        ),
    )


async def create_hub(
    db: AsyncSession,
    data: HubCreate,
    user: User,
) -> HubOut:
    if user.role not in {Role.ADMIN, Role.HUB_SUPERVISOR}:
        raise PermissionDeniedError("Only admins and supervisors can create hubs.")
    now = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    hub = Hub(
        **data.model_dump(),
        cct_status="published",
        cct_author_id=user.id,
        cct_created=now,
        cct_modified=now,
    )
    db.add(hub)
    try:
        await db.commit()
        await db.refresh(hub)
    except Exception:
        await db.rollback()
        raise
    return _hub_out(hub, RoleCounts())
