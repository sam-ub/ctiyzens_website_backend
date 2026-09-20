"""
Pydantic schemas for the users module.
"""
from pydantic import BaseModel, ConfigDict, Field


class UserListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    first_name: str
    last_name: str
    email: str
    whatsapp_number: str | None
    hub_id: int | None
    role: str
    runner: bool
    run_tracker: bool
    run_leader: bool


class AssignHubRequest(BaseModel):
    hub_id: int = Field(gt=0)


class PeopleSummaryOut(BaseModel):
    total: int
    runners: int
    run_trackers: int
    run_leaders: int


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
