"""
Pydantic schemas for the hubs module.
"""

from pydantic import BaseModel, ConfigDict, Field


class RoleCounts(BaseModel):
    total: int = 0
    runners: int = 0
    run_trackers: int = 0
    run_leaders: int = 0
    hub_coordinators: int = 0
    supervisors: int = 0
    admins: int = 0


class HubOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    hub_name: str | None
    hub_city: str | None
    country: str | None
    hub_address: str | None
    hub_image: str | None
    located_at: str | None
    hosting_organisation: str | None
    members: RoleCounts = Field(default_factory=RoleCounts)


class HubCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    hub_name: str = Field(min_length=1, max_length=255)
    hub_city: str = Field(min_length=1, max_length=255)
    country: str = Field(min_length=1, max_length=100)
    hub_address: str | None = Field(default=None, max_length=255)
    hosting_organisation: str | None = Field(default=None, max_length=255)


class NetworkSummaryOut(RoleCounts):
    hubs: int = 0


class PublicImpactOut(BaseModel):
    """Homepage counters. Public, no per-user data."""

    air_quality_readings: int
    registered_users: int
    runs: int
    hubs: int
    countries: int
