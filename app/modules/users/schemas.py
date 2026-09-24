"""
Pydantic schemas for the users module.
"""
import datetime

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from app.models.user import Role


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
    last_login_at: datetime.datetime | None
    training_completed: int = 0


class AssignHubRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    whatsapp_number: str | None = Field(default=None, min_length=5, max_length=20)
    sex: str | None = Field(default=None, min_length=1, max_length=50)
    user_location_country: str | None = Field(default=None, min_length=1, max_length=100)
    hub_id: int | None = Field(default=None, gt=0)
    short_bio: str | None = Field(default=None, max_length=2000)
    profile_photo_url: HttpUrl | None = None

    @model_validator(mode="after")
    def contains_changes(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        return self


class ChangeRoleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role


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
