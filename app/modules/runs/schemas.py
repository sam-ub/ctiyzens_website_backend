"""
Pydantic schemas for the runs module.
"""
import datetime
import json
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    HttpUrl,
    field_validator,
    model_validator,
)

from app.modules.media.schemas import MAX_RUN_IMAGE_BYTES, ProjectImageContentType


def validate_route(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError("Route must be valid GeoJSON.") from exc
    if not isinstance(value, dict):
        raise TypeError("Route must be a GeoJSON LineString or Feature.")

    geometry = value.get("geometry") if value.get("type") == "Feature" else value
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
        raise ValueError("Route geometry must be a GeoJSON LineString.")
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        raise ValueError("Route must contain at least two coordinates.")
    for coordinate in coordinates:
        if (
            not isinstance(coordinate, (list, tuple))
            or len(coordinate) < 2
            or not all(isinstance(item, (int, float)) for item in coordinate[:2])
            or not -180 <= coordinate[0] <= 180
            or not -90 <= coordinate[1] <= 90
        ):
            raise ValueError("Route coordinates must be valid [longitude, latitude] pairs.")
    return value


class RunWriteBase(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    run_name: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1)
    image_url: HttpUrl | None = None
    date: datetime.date
    start_time: datetime.time
    starting_address: str = Field(min_length=1)
    meeting_address: str | None = None
    country: str = Field(min_length=1, max_length=255)
    hub_ref_id: int = Field(gt=0)
    project_id: int | None = Field(default=None, gt=0)
    whatsapp_link: HttpUrl
    sensor_package_names: list[str] = Field(min_length=1, max_length=100)
    route: dict[str, Any]

    @field_validator("sensor_package_names")
    @classmethod
    def sensors_are_unique(cls, value: list[str]) -> list[str]:
        cleaned = [sensor.strip() for sensor in value]
        if any(not sensor for sensor in cleaned):
            raise ValueError("Sensor IDs cannot be blank.")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("A sensor can only be selected once.")
        return cleaned

    @field_validator("route", mode="before")
    @classmethod
    def route_is_linestring(cls, value: Any) -> dict[str, Any]:
        return validate_route(value)


class RunCreate(RunWriteBase):
    pass


class GoogleRouteImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    url: HttpUrl


class GoogleRouteImportOut(BaseModel):
    route: dict[str, Any]


class RunUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    run_name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, min_length=1)
    image_url: HttpUrl | None = None
    date: datetime.date | None = None
    start_time: datetime.time | None = None
    starting_address: str | None = Field(default=None, min_length=1)
    meeting_address: str | None = None
    country: str | None = Field(default=None, min_length=1, max_length=255)
    hub_ref_id: int | None = Field(default=None, gt=0)
    project_id: int | None = Field(default=None, gt=0)
    whatsapp_link: HttpUrl | None = None
    sensor_package_names: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=100,
    )
    route: dict[str, Any] | None = None

    @model_validator(mode="after")
    def contains_changes(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        if "whatsapp_link" in self.model_fields_set and self.whatsapp_link is None:
            raise ValueError("A WhatsApp group link is required.")
        return self

    @field_validator("sensor_package_names")
    @classmethod
    def sensors_are_unique(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = [sensor.strip() for sensor in value]
        if any(not sensor for sensor in cleaned):
            raise ValueError("Sensor IDs cannot be blank.")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("A sensor can only be selected once.")
        return cleaned

    @field_validator("route", mode="before")
    @classmethod
    def route_is_linestring(cls, value: Any) -> dict[str, Any] | None:
        return None if value is None else validate_route(value)


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    public_slug: str
    run_name: str | None
    run_description: str | None
    run_distance: float | None
    route: dict[str, Any] | None = None
    date: datetime.date | None
    starting_time: datetime.time | None
    city: str | None
    country: str | None
    starting_address: str | None
    starting_location: str | None
    end_address: str | None
    run_image: str | None
    project_id: int | None
    whatsapp_group_chat_link: str | None
    hub_ref_id: int | None
    hub_name: str | None = None
    organiser_id: int | None
    organiser_email_address: str | None
    cct_status: str | None
    participant_count: int = 0
    is_joined: bool = False
    #: Still taking registrations: until an hour after the start, local time.
    registration_open: bool = False
    registration_closes_at: datetime.datetime | None = None
    sensor_package_names: list[str] = Field(default_factory=list)

    @field_validator("route", mode="before")
    @classmethod
    def deserialize_route(cls, value: Any) -> dict[str, Any] | None:
        if value is None or isinstance(value, dict):
            return value
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                return None
            return parsed if isinstance(parsed, dict) else None
        return None


class RunFilters(BaseModel):
    hub_id: int | None = None
    country: str | None = None
    project_id: int | None = None
    from_date: datetime.date | None = None
    to_date: datetime.date | None = None
    #: Restrict the archive to runs the authenticated user attended, plus
    #: runs in their hub when they are run-management staff.
    personal: bool = False
    #: Restrict to runs still taking registrations — the sign-up feed's view.
    #: Archive consumers (the data portal) set this False to reach past runs.
    upcoming: bool = True


#: Version of the participant consent text shown before joining a run. The
#: text itself lives in the frontend translations (RunConsent.*); bump this
#: whenever that text changes so stale clients are refused and each booking
#: records exactly which wording the runner agreed to.
RUN_CONSENT_VERSION = "2026-10-23"


class RunConsentFields(BaseModel):
    """Mandatory consent to photos, video and data use when booking a run."""

    consent_accepted: Literal[True]
    consent_version: str = Field(max_length=32)

    @field_validator("consent_version")
    @classmethod
    def current_version(cls, value: str) -> str:
        if value != RUN_CONSENT_VERSION:
            raise ValueError(
                "The consent terms have changed. Reload the page and agree to the current terms."
            )
        return value


class JoinRunRequest(RunConsentFields):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    shirt_size: str | None = Field(default=None, min_length=1, max_length=10)
    whatsapp_number: str = Field(min_length=5, max_length=255)


class AircastSyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    sensor_package_names: list[str] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_sensors(self):
        if len(set(self.sensor_package_names)) != len(self.sensor_package_names):
            raise ValueError("sensor_package_names must not contain duplicates")
        return self


class AircastSyncOut(BaseModel):
    devices: int


class AssignableSensorOut(BaseModel):
    sensor_package_name: str
    hub_id: int | None
    hub_name: str | None
    city: str | None


class BookingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: int | None
    runner_id: int | None
    runner_first_name: str | None
    runner_last_name: str | None
    runner_shirt_size: str | None
    email_address: str | None
    whatsapp_number: str | None
    consent_version: str | None = None
    consent_given_at: datetime.datetime | None = None


class JoinRunOut(BaseModel):
    booking: BookingOut
    whatsapp_group_chat_link: str


class ParticipantEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    user_id: int = Field(gt=0)
    shirt_size: str | None = Field(default=None, max_length=10)
    whatsapp_number: str | None = Field(default=None, min_length=5, max_length=255)


class ParticipantsRequest(BaseModel):
    participants: list[ParticipantEntry] = Field(min_length=1, max_length=500)

    @field_validator("participants")
    @classmethod
    def unique_users(cls, values: list[ParticipantEntry]) -> list[ParticipantEntry]:
        if len({value.user_id for value in values}) != len(values):
            raise ValueError("Each user_id may only appear once.")
        return values


class InvitationsRequest(BaseModel):
    emails: list[EmailStr] = Field(min_length=1, max_length=500)

    @field_validator("emails")
    @classmethod
    def unique_emails(cls, values: list[EmailStr]) -> list[EmailStr]:
        if len({str(value).casefold() for value in values}) != len(values):
            raise ValueError("Each email may only appear once.")
        return values


class InvitationCreated(BaseModel):
    email: EmailStr
    expires_at: datetime.datetime


class InvitationDetails(BaseModel):
    email: EmailStr
    expires_at: datetime.datetime
    run: RunOut


class InvitationAcceptRequest(RunConsentFields):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    shirt_size: str | None = Field(default=None, min_length=1, max_length=10)
    whatsapp_number: str = Field(min_length=5, max_length=255)


class RunDecisionOut(BaseModel):
    id: int
    status: Literal["published", "rejected"]


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sensor_package_name: str
    city: str | None
    hub_id: int | None


class ReadingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    time: datetime.datetime
    latitude: float | None
    longitude: float | None
    pm2_5: float | None
    pm10: float | None
    pm1: float | None
    rh: float | None
    f: float | None
    pm2_5_airquality: str | None


class SessionReadingsOut(BaseModel):
    id: int
    title: str | None
    start_time_local: datetime.datetime | None
    end_time_local: datetime.datetime | None
    city: str | None
    sensor_package_name: str | None
    sensor_name: str | None
    measurements_count: int | None
    pm2_5_average_value: float | None
    pm10_average_value: float | None
    pm1_average_value: float | None
    device: DeviceOut | None
    readings: list[ReadingOut]


class RunReadingsOut(BaseModel):
    run_id: int
    sessions: list[SessionReadingsOut]
    #: Every measurement the run's sessions hold, not the number returned.
    readings_total: int
    readings_returned: int
    limit: int
    offset: int = Field(ge=0)
    #: Set when the caller asked for a per-sensor sample; limit/offset were
    #: then ignored.
    per_session: int | None = None


class ObservationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    root_id: int
    spotted_at: datetime.datetime | None
    latitude: float | None
    longitude: float | None
    city: str | None
    description: str | None
    image: str | None
    images_path: list[str] | None
    positive_features_spot: str | None
    negative_features_spot: str | None
    observation_type_on_the_move: str | None


class RunObservationsOut(BaseModel):
    run_id: int
    observations: list[ObservationOut]
    observations_total: int
    limit: int
    offset: int = Field(ge=0)


class TagCount(BaseModel):
    label: str
    count: int


class PeakReading(BaseModel):
    pm2_5: float
    time: datetime.datetime | None = None
    latitude: float | None = None
    longitude: float | None = None
    air_quality: str | None = None


class SensorReadingPoint(BaseModel):
    time: datetime.datetime
    pm2_5: float
    latitude: float | None = None
    longitude: float | None = None


class SensorFacts(BaseModel):
    session_id: int
    name: str
    sensor_package_name: str | None = None
    readings_count: int = 0
    duration_minutes: int | None = None
    mean_pm2_5: float | None = None
    max_pm2_5: float | None = None
    min_pm2_5: float | None = None
    aqi_band: str | None = None
    readings: list[SensorReadingPoint] = Field(default_factory=list)
    has_data: bool = False


class AirQualityFacts(BaseModel):
    sensor_count: int = 0
    sensor_names: list[str] = Field(default_factory=list)
    sensors: list[SensorFacts] = Field(default_factory=list)
    readings_count: int = 0
    duration_minutes: int | None = None
    mean_pm2_5: float | None = None
    max_pm2_5: float | None = None
    min_pm2_5: float | None = None
    aqi_band: str | None = None
    peak: PeakReading | None = None
    has_data: bool = False


class ObservationHighlight(BaseModel):
    root_id: int
    description: str | None = None
    image_url: str | None = None
    tags: list[str] = Field(default_factory=list)
    spotted_at: datetime.datetime | None = None


class HeatPointIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recorded_at: datetime.datetime
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    temperature: float
    humidity: float

    @field_validator("recorded_at")
    @classmethod
    def store_wall_clock(cls, value: datetime.datetime) -> datetime.datetime:
        if value.tzinfo is not None:
            return value.replace(tzinfo=None)
        return value


class HeatUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    sensor_package_name: str = Field(min_length=1, max_length=255)
    points: list[HeatPointIn] = Field(min_length=1, max_length=20_000)


class HeatPointOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sensor_package_name: str
    latitude: float
    longitude: float
    temperature: float
    humidity: float
    recorded_at: datetime.datetime


class HeatSensorFacts(BaseModel):
    sensor_package_name: str
    readings_count: int = 0
    mean_temperature: float | None = None
    min_temperature: float | None = None
    max_temperature: float | None = None
    mean_humidity: float | None = None
    min_humidity: float | None = None
    max_humidity: float | None = None


class HeatFacts(BaseModel):
    readings_count: int = 0
    sensor_count: int = 0
    sensors: list[HeatSensorFacts] = Field(default_factory=list)
    mean_temperature: float | None = None
    min_temperature: float | None = None
    max_temperature: float | None = None
    mean_humidity: float | None = None
    min_humidity: float | None = None
    max_humidity: float | None = None
    has_data: bool = False


class HeatReadingsOut(BaseModel):
    run_id: int
    summary: HeatFacts
    points: list[HeatPointOut]


class ObservationFacts(BaseModel):
    total: int = 0
    positive_tags: list[TagCount] = Field(default_factory=list)
    negative_tags: list[TagCount] = Field(default_factory=list)
    types: list[TagCount] = Field(default_factory=list)
    snippets: list[str] = Field(default_factory=list)
    photo_urls: list[str] = Field(default_factory=list)
    positive_highlights: list[ObservationHighlight] = Field(default_factory=list)
    negative_highlights: list[ObservationHighlight] = Field(default_factory=list)
    has_data: bool = False


class BriefFactsOut(BaseModel):
    run_id: int
    run_name: str | None = None
    run_description: str | None = None
    run_image: str | None = None
    date: datetime.date | None = None
    starting_time: datetime.time | None = None
    city: str | None = None
    country: str | None = None
    starting_address: str | None = None
    hub_name: str | None = None
    project_name: str | None = None
    organiser_name: str | None = None
    distance_km: float | None = None
    participant_count: int = 0
    air_quality: AirQualityFacts
    observations: ObservationFacts
    heat: HeatFacts = Field(default_factory=HeatFacts)


class BriefNarrative(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    headline: str = Field(min_length=1, max_length=280)
    what_we_did: str = Field(min_length=1, max_length=4000)
    findings: list[str] = Field(min_length=1, max_length=6)
    lived_experience: str = Field(min_length=1, max_length=4000)
    recommendations: list[str] = Field(min_length=1, max_length=6)
    ask: str = Field(min_length=1, max_length=2000)

    @field_validator("findings", "recommendations", mode="before")
    @classmethod
    def coerce_list(cls, values: object) -> object:
        if isinstance(values, str):
            return [item.strip() for item in values.splitlines() if item.strip()]
        return values

    @field_validator("findings", "recommendations")
    @classmethod
    def non_empty_items(cls, values: list[str]) -> list[str]:
        cleaned = [item.strip() for item in values if item.strip()]
        if not cleaned:
            raise ValueError("At least one item is required.")
        return cleaned


class BriefDraftOut(BaseModel):
    facts: BriefFactsOut
    narrative: BriefNarrative


# What the on-screen report works out in the browser (hotspots, plain words,
# data checks, per-sensor stats), sent with the export so the PowerPoint shows
# the same sections. Text arrives already translated; times are epoch ms of the
# local wall clock, as the report charts use them.


class BriefStat(BaseModel):
    label: str = Field(max_length=200)
    value: str = Field(max_length=200)
    note: str | None = Field(default=None, max_length=400)


class BriefTextBlock(BaseModel):
    title: str = Field(max_length=300)
    items: list[str] = Field(default_factory=list, max_length=20)


class BriefPlainWords(BaseModel):
    title: str = Field(max_length=200)
    text: str = Field(max_length=2000)
    # Share of readings per PM2.5 band (Good … Hazardous), 0–100.
    mix: list[float] = Field(default_factory=list, max_length=6)
    mix_label: str = Field(default="", max_length=400)
    health_title: str = Field(max_length=200)
    health: list[str] = Field(default_factory=list, max_length=4)
    note: str | None = Field(default=None, max_length=600)


class BriefChartWindow(BaseModel):
    start: float
    end: float
    rank: int = Field(ge=1)


class BriefSensorCard(BaseModel):
    name: str = Field(max_length=200)
    subtitle: str = Field(default="", max_length=200)
    stats: list[BriefStat] = Field(default_factory=list, max_length=4)
    notes: list[str] = Field(default_factory=list, max_length=8)
    # [epoch ms, PM2.5] chart points and [lat, lon, PM2.5] map points.
    chart: list[tuple[float, float]] = Field(default_factory=list, max_length=6000)
    track: list[tuple[float, float, float]] = Field(default_factory=list, max_length=2000)


class BriefHotspotShape(BaseModel):
    rank: int = Field(ge=1)
    colour: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    confirmed: bool = True
    line: list[tuple[float, float]] = Field(default_factory=list, max_length=400)
    pin: tuple[float, float]


class BriefHotspotCard(BaseModel):
    rank: int = Field(ge=1)
    name: str = Field(max_length=300)
    where: str = Field(default="", max_length=100)
    tags: list[str] = Field(default_factory=list, max_length=4)
    confirmed: bool = True
    levels: list[str] = Field(default_factory=list, max_length=4)
    details: list[BriefStat] = Field(default_factory=list, max_length=4)
    photos: list[str] = Field(default_factory=list, max_length=2)


class BriefHotspots(BaseModel):
    eyebrow: str = Field(max_length=200)
    title: str = Field(max_length=300)
    intro: str = Field(max_length=2000)
    map_title: str = Field(default="", max_length=300)
    legend: list[str] = Field(default_factory=list, max_length=6)
    route: list[tuple[float, float, float]] = Field(default_factory=list, max_length=3000)
    shapes: list[BriefHotspotShape] = Field(default_factory=list, max_length=40)
    items: list[BriefHotspotCard] = Field(default_factory=list, max_length=12)
    none: str | None = Field(default=None, max_length=600)
    # Shown under the cards when there are more hotspots than cards.
    more: str | None = Field(default=None, max_length=300)


class BriefHeatTile(BaseModel):
    label: str = Field(max_length=200)
    value: str = Field(max_length=200)
    note: str | None = Field(default=None, max_length=200)
    # The heat level's colour (accent bar) and readable text colour.
    colour: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    text_colour: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")


class BriefHeatBand(BaseModel):
    label: str = Field(max_length=100)
    minutes: float = Field(ge=0)
    colour: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class BriefHeat(BaseModel):
    """Heat stress (NWS Heat Index), only for runs with heat-logger data."""

    section_title: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=600)
    tiles: list[BriefHeatTile] = Field(default_factory=list, max_length=4)
    time_title: str = Field(default="", max_length=200)
    time_note: str = Field(default="", max_length=300)
    bands: list[BriefHeatBand] = Field(default_factory=list, max_length=6)
    finding: str = Field(default="", max_length=800)
    hotspots_title: str = Field(default="", max_length=200)
    hotspots_intro: str = Field(default="", max_length=2000)
    hotspots_none: str | None = Field(default=None, max_length=600)
    hotspot_items: list[BriefHotspotCard] = Field(default_factory=list, max_length=12)
    checks_title: str = Field(default="", max_length=200)
    checks: list[str] = Field(default_factory=list, max_length=6)


class BriefAnalysts(BaseModel):
    eyebrow: str = Field(max_length=200)
    title: str = Field(max_length=300)
    columns: list[str] = Field(default_factory=list, max_length=8)
    rows: list[list[str]] = Field(default_factory=list, max_length=12)
    methods_title: str = Field(default="", max_length=200)
    methods: list[str] = Field(default_factory=list, max_length=6)


class BriefReportExtras(BaseModel):
    glance: list[BriefStat] = Field(default_factory=list, max_length=4)
    time_label: str | None = Field(default=None, max_length=100)
    distance_label: str | None = Field(default=None, max_length=100)
    checks: BriefTextBlock | None = None
    metrics: list[BriefStat] = Field(default_factory=list, max_length=4)
    plain: BriefPlainWords | None = None
    sensors: list[BriefSensorCard] = Field(default_factory=list, max_length=12)
    chart_start: float | None = None
    chart_end: float | None = None
    windows: list[BriefChartWindow] = Field(default_factory=list, max_length=10)
    sensor_caption: str | None = Field(default=None, max_length=600)
    hotspots: BriefHotspots | None = None
    heat_missing: str | None = Field(default=None, max_length=600)
    heat: BriefHeat | None = None
    linked: BriefTextBlock | None = None
    analysts: BriefAnalysts | None = None


class BriefExportIn(BriefNarrative):
    """The edited narrative, plus the report sections worked out on screen."""

    report: BriefReportExtras | None = None


# --- Story map -------------------------------------------------------------

StorySlotName = Literal["start_group", "process", "end_group"]
STORY_CAPTION_MAX = 500


class StoryPhotoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slot: StorySlotName
    caption: str | None
    image_url: str
    created_at: datetime.datetime


class StoryPhotoPresign(BaseModel):
    """Ask for a direct-to-S3 upload slot for one story photo."""

    model_config = ConfigDict(extra="forbid")

    content_type: ProjectImageContentType
    size_bytes: int = Field(ge=1, le=MAX_RUN_IMAGE_BYTES)


class StoryPhotoCreate(BaseModel):
    """Add a photo the browser has already uploaded to S3."""

    model_config = ConfigDict(extra="forbid")

    slot: StorySlotName
    caption: str | None = Field(default=None, max_length=STORY_CAPTION_MAX + 100)
    object_key: str = Field(min_length=1, max_length=512)


class StoryPhotoUpdate(BaseModel):
    caption: str | None = Field(default=None, max_length=STORY_CAPTION_MAX)

    @field_validator("caption")
    @classmethod
    def strip_caption(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        return value or None


class StoryRunOut(BaseModel):
    """What the story map's opening slide says about the run."""

    id: int
    name: str | None
    description: str | None
    date: datetime.date | None
    starting_time: datetime.time | None
    starting_address: str | None
    city: str | None
    country: str | None
    hub_name: str | None
    project_name: str | None
    distance_km: float | None
    participant_count: int = 0


class RunStoryOut(BaseModel):
    """A run's story photos and whether its story map can open yet."""

    run_id: int
    run: StoryRunOut
    photos: list[StoryPhotoOut]
    has_gps_track: bool
    #: Compulsory slots that still have no photo.
    missing_slots: list[StorySlotName]
    #: True once every compulsory slot has a photo and the run has a GPS track.
    ready: bool
