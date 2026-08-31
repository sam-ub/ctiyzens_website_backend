"""
Pydantic schemas for the users module.
"""
from pydantic import BaseModel


class LeadershipStats(BaseModel):
    runs_created: int
    awaiting_approval: int


class HubOverviewStats(BaseModel):
    members: int
    pending_approvals: int
    upcoming_runs: int


class NetworkOverviewStats(BaseModel):
    people: int
    live_hubs: int
    coordinators: int
    media_tasks: int = 0


class UserStatsOut(BaseModel):
    """Dashboard summary for the signed-in user.

    Personal activity is always present. Nested blocks are filled only for
    roles that need them; everyone else gets null.
    """

    role: str
    km_collected: float
    points_collected: int
    runs_joined: int
    training_completed: int | None = None
    leadership: LeadershipStats | None = None
    hub: HubOverviewStats | None = None
    network: NetworkOverviewStats | None = None
