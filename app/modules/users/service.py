"""
Business logic for the users module.
"""
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import Role, User
from app.modules.users import repository
from app.modules.users.schemas import (
    HubOverviewStats,
    LeadershipStats,
    NetworkOverviewStats,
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
        training_completed=None,
        leadership=leadership,
        hub=hub,
        network=network,
    )
