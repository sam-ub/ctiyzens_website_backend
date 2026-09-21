"""
Business logic for the users module.
"""
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.models.user import Role, User
from app.modules.auth.schemas import UserOut
from app.modules.users import repository
from app.modules.users.schemas import (
    HubOverviewStats,
    LeadershipStats,
    NetworkOverviewStats,
    PeopleSummaryOut,
    UserListItem,
    UserStatsOut,
)

# Placeholder until observation points are aggregated from Spotteron /
# information_hub. Swap this constant (or the call site) when that lands.
DEFAULT_POINTS_COLLECTED = 0

_LEADERSHIP_ROLES = {
    Role.RUN_LEADER,
    Role.HUB_COORDINATOR,
    Role.HUB_SUPERVISOR,
    Role.COMMS,
    Role.ADMIN,
}
_HUB_ROLES = {Role.HUB_COORDINATOR}
_NETWORK_ROLES = {Role.HUB_SUPERVISOR, Role.COMMS, Role.ADMIN}
_USER_SEARCH_ROLES = {Role.HUB_COORDINATOR, Role.HUB_SUPERVISOR, Role.ADMIN}


def _user_directory_hub(user: User, requested_hub_id: int | None) -> int | None:
    if user.role not in _USER_SEARCH_ROLES:
        raise PermissionDeniedError()
    if user.role == Role.HUB_COORDINATOR:
        if user.hub_id is None:
            raise PermissionDeniedError("Your profile is not linked to a hub.")
        if requested_hub_id is not None and requested_hub_id != user.hub_id:
            raise PermissionDeniedError("You may only view people in your own hub.")
        return user.hub_id
    return requested_hub_id


async def list_users(
    db: AsyncSession,
    user: User,
    *,
    query: str | None,
    hub_id: int | None,
    role: Role | None,
    limit: int,
    offset: int,
) -> list[UserListItem]:
    scoped_hub_id = _user_directory_hub(user, hub_id)
    users = await repository.list_users(
        db,
        query=query,
        hub_id=scoped_hub_id,
        role=role,
        limit=limit,
        offset=offset,
    )
    return [UserListItem.model_validate(item) for item in users]


async def get_people_summary(
    db: AsyncSession,
    user: User,
    *,
    hub_id: int | None,
) -> PeopleSummaryOut:
    scoped_hub_id = _user_directory_hub(user, hub_id)
    total, runners, run_trackers, run_leaders = await repository.people_summary(
        db,
        hub_id=scoped_hub_id,
    )
    return PeopleSummaryOut(
        total=total,
        runners=runners,
        run_trackers=run_trackers,
        run_leaders=run_leaders,
    )


async def get_me_stats(db: AsyncSession, user: User) -> UserStatsOut:
    km_collected = await repository.sum_km_collected(db, user.id)
    runs_joined = await repository.count_runs_joined(db, user.id)

    leadership = None
    if user.role in _LEADERSHIP_ROLES:
        hub_id = user.hub_id if user.role == Role.HUB_COORDINATOR else None
        leadership = LeadershipStats(
            runs_created=await repository.count_runs_created(db, user.id),
            awaiting_approval=await repository.count_pending_runs(db, hub_id),
        )

    hub = None
    if user.role in _HUB_ROLES and user.hub_id is not None:
        hub = HubOverviewStats(
            members=await repository.count_hub_members(db, user.hub_id),
            pending_approvals=await repository.count_pending_runs(db, user.hub_id),
            upcoming_runs=await repository.count_upcoming_runs(db, user.hub_id),
        )
    elif user.role in _HUB_ROLES:
        hub = HubOverviewStats(members=0, pending_approvals=0, upcoming_runs=0)

    network = None
    if user.role in _NETWORK_ROLES:
        network = NetworkOverviewStats(
            people=await repository.count_people(db),
            live_hubs=await repository.count_live_hubs(db),
            coordinators=await repository.count_coordinators(db),
            media_tasks=0,
        )

    return UserStatsOut(
        role=user.role.value,
        km_collected=round(km_collected, 1),
        points_collected=DEFAULT_POINTS_COLLECTED,
        runs_joined=runs_joined,
        training_completed=await repository.count_training_completed(db, user.id),
        leadership=leadership,
        hub=hub,
        network=network,
    )


async def assign_own_hub(db: AsyncSession, user: User, hub_id: int) -> UserOut:
    hub = await repository.get_published_hub(db, hub_id)
    if hub is None:
        raise NotFoundError("That hub is not available.")
    user.hub_id = hub.id
    try:
        await db.commit()
        await db.refresh(user)
    except Exception:
        await db.rollback()
        raise
    return UserOut.model_validate(user)
