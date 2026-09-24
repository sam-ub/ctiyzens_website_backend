"""
Business logic for the users module.
"""
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.models.user import Role, User
from app.modules.auth.schemas import UserOut
from app.modules.users import repository
from app.modules.users.schemas import (
    AssignHubRequest,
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
    training_counts = await repository.training_completed_by_user(
        db, [item.id for item in users]
    )
    return [
        UserListItem.model_validate(item).model_copy(
            update={"training_completed": training_counts.get(item.id, 0)}
        )
        for item in users
    ]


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


async def update_me(
    db: AsyncSession,
    user: User,
    data: AssignHubRequest,
) -> UserOut:
    changes = data.model_dump(exclude_unset=True)
    hub = None
    if "hub_id" in changes:
        hub = await repository.get_published_hub(db, changes["hub_id"])
        if hub is None:
            raise NotFoundError("That hub is not available.")
    for field, value in changes.items():
        if field == "profile_photo_url":
            value = str(value) if value else None
        setattr(user, field, value)
    if hub is not None:
        user.chosen_cityzens_hub = hub.hub_name
        user.user_location_city = hub.hub_city
    try:
        await db.commit()
        await db.refresh(user)
    except Exception:
        await db.rollback()
        raise
    return UserOut.model_validate(user)


async def change_role(
    db: AsyncSession,
    actor: User,
    user_id: int,
    role: Role,
) -> UserListItem:
    if actor.role != Role.ADMIN:
        raise PermissionDeniedError("Only admins can change roles.")
    target = await repository.get_user(db, user_id)
    if target is None:
        raise NotFoundError("User not found.")
    if target.role == Role.ADMIN:
        raise PermissionDeniedError("An admin's role cannot be changed.")
    target.role = role
    if role in {Role.RUNNER, Role.RUN_TRACKER, Role.RUN_LEADER}:
        target.runner = True
        target.run_tracker = role in {Role.RUN_TRACKER, Role.RUN_LEADER}
        target.run_leader = role == Role.RUN_LEADER
    try:
        await db.commit()
        await db.refresh(target)
    except Exception:
        await db.rollback()
        raise
    training = await repository.count_training_completed(db, target.id)
    return UserListItem.model_validate(target).model_copy(
        update={"training_completed": training}
    )
