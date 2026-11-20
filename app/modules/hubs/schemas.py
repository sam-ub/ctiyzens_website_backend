"""
Pydantic schemas for the hubs module.
"""

import datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)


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


# ---------------------------------------------------------------- hub pages
#
# What a hub's coordinators write about their hub. Stored as JSONB on
# hub_pages.content and checked here on every save, so the website can trust
# every field it reads back.

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"


def _clean_url(value: str | None, *, allow_relative: bool = True) -> str | None:
    """Accept https:// links, and site paths like /hubs/x.jpg. Nothing else."""

    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if any(char.isspace() for char in value) or len(value) > 2048:
        raise ValueError("Enter a single web address without spaces.")
    if value.startswith("https://") and len(value) > len("https://"):
        return value
    if allow_relative and value.startswith("/") and not value.startswith("//"):
        return value
    raise ValueError("Links must start with https://")


def _clean_https(value: str | None) -> str | None:
    return _clean_url(value, allow_relative=False)


ImageUrl = Annotated[str | None, AfterValidator(_clean_url)]
LinkUrl = Annotated[str | None, AfterValidator(_clean_https)]
RequiredLinkUrl = Annotated[str, AfterValidator(_clean_https)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class HubStat(_Strict):
    value: str = Field(min_length=1, max_length=20)
    label: str = Field(min_length=1, max_length=80)


class HubTheme(_Strict):
    title: str = Field(min_length=1, max_length=80)
    body: str | None = Field(default=None, max_length=400)


class HubActivity(_Strict):
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(default="", max_length=600)


class HubHighlight(_Strict):
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(default="", max_length=400)
    image_url: ImageUrl = None
    link_url: LinkUrl = None


class HubPartner(_Strict):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["partner", "donor"] = "partner"
    logo_url: ImageUrl = None
    url: LinkUrl = None


class HubSocial(_Strict):
    label: str = Field(min_length=1, max_length=60)
    url: RequiredLinkUrl


class HubPerson(_Strict):
    """A coordinator typed in by hand. Shown only while the platform has no
    hub coordinators with an account in this hub."""

    name: str = Field(min_length=1, max_length=120)
    role: str = Field(default="", max_length=120)
    bio: str = Field(default="", max_length=600)
    photo_url: ImageUrl = None


class HubPageContent(_Strict):
    # Hero
    tagline: str = Field(default="", max_length=160)
    intro: str = Field(default="", max_length=600)
    hero_images: list[Annotated[str, AfterValidator(_clean_url)]] = Field(
        default_factory=list, max_length=3
    )
    video_url: LinkUrl = None
    # At a glance: the hub's own numbers. Platform counts are added live.
    stats: list[HubStat] = Field(default_factory=list, max_length=6)
    # About
    mission: str = Field(default="", max_length=1500)
    what_we_do: str = Field(default="", max_length=1500)
    scope: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]] = Field(
        default_factory=list, max_length=12
    )
    themes: list[HubTheme] = Field(default_factory=list, max_length=6)
    sdgs: list[int] = Field(default_factory=list, max_length=17)
    activities: list[HubActivity] = Field(default_factory=list, max_length=8)
    highlights: list[HubHighlight] = Field(default_factory=list, max_length=8)
    # People
    people_intro: str = Field(default="", max_length=600)
    coordinators_fallback: list[HubPerson] = Field(default_factory=list, max_length=6)
    # Partners, location, socials
    partners: list[HubPartner] = Field(default_factory=list, max_length=24)
    address_lines: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]] = Field(
        default_factory=list, max_length=4
    )
    location_image: ImageUrl = None
    map_url: LinkUrl = None
    socials: list[HubSocial] = Field(default_factory=list, max_length=10)
    radio_note: str = Field(default="", max_length=200)
    cta_image: ImageUrl = None

    @field_validator("sdgs")
    @classmethod
    def _valid_sdgs(cls, value: list[int]) -> list[int]:
        if any(goal < 1 or goal > 17 for goal in value):
            raise ValueError("SDGs are numbered 1 to 17.")
        return sorted(set(value))


class HubPageWrite(_Strict):
    #: Only admins and hub supervisors may change the slug; coordinators'
    #: values are ignored (see service.save_page).
    slug: str | None = Field(default=None, min_length=2, max_length=80, pattern=SLUG_PATTERN)
    is_published: bool = False
    content: HubPageContent


class HubPageHubOut(BaseModel):
    id: int
    name: str | None
    city: str | None
    country: str | None
    address: str | None
    hosting_organisation: str | None
    hosting_organisation_url: str | None


class HubPageEditOut(BaseModel):
    """What the dashboard editor loads: the page even when unpublished."""

    hub: HubPageHubOut
    slug: str
    is_published: bool
    exists: bool
    content: HubPageContent
    updated_at: datetime.datetime | None
    can_change_slug: bool


class HubPageCounts(BaseModel):
    cityzens: int
    runs_held: int
    air_readings: int


class HubPageRunOut(BaseModel):
    id: int
    name: str | None
    date: datetime.date | None
    starting_time: datetime.time | None
    starting_location: str | None
    distance_km: float | None
    public_slug: str
    participants: int


class HubPagePersonOut(BaseModel):
    id: int | None
    name: str
    initials: str
    role: str
    bio: str | None
    photo_url: str | None


class HubPageStoryOut(BaseModel):
    id: int
    slug: str
    title: str
    summary: str
    cover_url: str | None
    category: str
    published_at: datetime.datetime | None


class HubPageOut(BaseModel):
    """The public hub page: what coordinators wrote plus live platform data."""

    slug: str
    hub: HubPageHubOut
    content: HubPageContent
    updated_at: datetime.datetime | None
    counts: HubPageCounts
    upcoming_runs: list[HubPageRunOut]
    recent_runs: list[HubPageRunOut]
    coordinators: list[HubPagePersonOut]
    run_leaders: list[HubPagePersonOut]
    stories: list[HubPageStoryOut]
