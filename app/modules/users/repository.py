"""
Data-access for user dashboard stats. Service.py stays about which
blocks to include per role; SQL lives here.
"""
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.hub import Hub
from app.models.run import Run, RunBooking
from app.models.user import Role, User

PUBLISHED_STATUSES = ("publish", "published", "approved")
PENDING_STATUSES = ("pending", "draft", "changes")


async def sum_km_collected(db: AsyncSession, user_id: int) -> float:
    result = await db.execute(
        select(func.coalesce(func.sum(Run.run_distance), 0.0))
        .select_from(RunBooking)
        .join(Run, Run.id == RunBooking.run_id)
        .where(RunBooking.runner_id == user_id)
    )
    return float(result.scalar_one())


async def count_runs_joined(db: AsyncSession, user_id: int) -> int:
    result = await db.execute(
        select(func.count(func.distinct(RunBooking.run_id))).where(
            RunBooking.runner_id == user_id,
            RunBooking.run_id.is_not(None),
        )
    )
    return int(result.scalar_one())


async def count_runs_created(db: AsyncSession, user_id: int) -> int:
    result = await db.execute(
        select(func.count(Run.id)).where(Run.organiser_id == user_id)
    )
    return int(result.scalar_one())


async def count_pending_runs(db: AsyncSession, hub_id: int | None = None) -> int:
    query = select(func.count(Run.id)).where(Run.cct_status.in_(PENDING_STATUSES))
    if hub_id is not None:
        query = query.where(Run.hub_ref_id == hub_id)
    result = await db.execute(query)
    return int(result.scalar_one())


async def count_upcoming_runs(db: AsyncSession, hub_id: int | None = None) -> int:
    query = select(func.count(Run.id)).where(
        Run.cct_status.in_(PUBLISHED_STATUSES),
        Run.date.is_not(None),
        Run.date >= date.today(),
    )
    if hub_id is not None:
        query = query.where(Run.hub_ref_id == hub_id)
    result = await db.execute(query)
    return int(result.scalar_one())


async def count_hub_members(db: AsyncSession, hub_id: int) -> int:
    result = await db.execute(select(func.count(User.id)).where(User.hub_id == hub_id))
    return int(result.scalar_one())


async def count_people(db: AsyncSession) -> int:
    result = await db.execute(select(func.count(User.id)).where(User.is_active.is_(True)))
    return int(result.scalar_one())


async def count_live_hubs(db: AsyncSession) -> int:
    result = await db.execute(
        select(func.count(Hub.id)).where(Hub.cct_status.in_(PUBLISHED_STATUSES))
    )
    return int(result.scalar_one())


async def count_coordinators(db: AsyncSession) -> int:
    result = await db.execute(
        select(func.count(User.id)).where(User.role == Role.HUB_COORDINATOR)
    )
    return int(result.scalar_one())
