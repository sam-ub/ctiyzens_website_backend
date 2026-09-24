"""
Data-access for user dashboard stats. Service.py stays about which
blocks to include per role; SQL lives here.
"""
import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.hub import Hub
from app.models.run import Run, RunBooking
from app.models.training import TrainingProgress
from app.models.user import Role, User

PUBLISHED_STATUSES = ("publish", "published", "approved")
PENDING_STATUSES = ("pending", "draft", "changes")
PUBLISHED_HUB_STATUSES = ("publish", "published", "approved")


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


async def count_training_completed(db: AsyncSession, user_id: int) -> int:
    result = await db.execute(
        select(func.count(TrainingProgress.id)).where(
            TrainingProgress.user_id == user_id,
            TrainingProgress.completed_at.is_not(None),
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
        Run.date >= datetime.datetime.now(datetime.UTC).date(),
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


async def people_summary(
    db: AsyncSession,
    *,
    hub_id: int | None,
) -> tuple[int, int, int, int]:
    statement = select(
        func.count(User.id),
        func.count(User.id).filter(User.role == Role.RUNNER),
        func.count(User.id).filter(User.role == Role.RUN_TRACKER),
        func.count(User.id).filter(User.role == Role.RUN_LEADER),
    ).where(User.is_active.is_(True))
    if hub_id is not None:
        statement = statement.where(User.hub_id == hub_id)
    row = (await db.execute(statement)).one()
    return tuple(int(value) for value in row)


async def list_users(
    db: AsyncSession,
    *,
    query: str | None,
    hub_id: int | None,
    role: Role | None,
    limit: int,
    offset: int,
) -> list[User]:
    statement = select(User).where(User.is_active.is_(True))
    if hub_id is not None:
        statement = statement.where(User.hub_id == hub_id)
    if role is not None:
        statement = statement.where(User.role == role)
    if query:
        pattern = f"%{query.strip()}%"
        statement = statement.where(
            func.concat_ws(" ", User.first_name, User.last_name, User.email).ilike(
                pattern
            )
        )
    result = await db.execute(
        statement.order_by(User.first_name, User.last_name, User.id)
        .offset(offset)
        .limit(limit)
    )
    return list(result.scalars().all())


async def training_completed_by_user(
    db: AsyncSession,
    user_ids: list[int],
) -> dict[int, int]:
    if not user_ids:
        return {}
    result = await db.execute(
        select(TrainingProgress.user_id, func.count(TrainingProgress.id))
        .where(
            TrainingProgress.user_id.in_(user_ids),
            TrainingProgress.completed_at.is_not(None),
        )
        .group_by(TrainingProgress.user_id)
    )
    return {int(user_id): int(count) for user_id, count in result.all()}


async def get_user(db: AsyncSession, user_id: int) -> User | None:
    return await db.get(User, user_id)


async def get_published_hub(db: AsyncSession, hub_id: int) -> Hub | None:
    result = await db.execute(
        select(Hub).where(
            Hub.id == hub_id,
            Hub.cct_status.in_(PUBLISHED_HUB_STATUSES),
        )
    )
    return result.scalar_one_or_none()
