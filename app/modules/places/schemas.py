"""Response contracts for place search and the data inside a place."""

import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from app.modules.aircast_sessions.schemas import TimeOfDay


class PlaceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    display_name: str
    kind: str | None
    admin_level: int | None
    country_code: str | None
    hub_id: int | None
    # Set when OSM only had a point or a line: the place is searched as a
    # circle (or band) this many metres wide, not an official outline.
    radius_m: int | None


class SessionSource(StrEnum):
    ALL = "all"
    RUNS = "runs"
    PERSONAL = "personal"


class Evidence(StrEnum):
    """How far a figure can be leaned on, from the number of sessions behind it."""

    NONE = "none"
    THIN = "thin"
    STRONG = "strong"


class PlaceSessionOut(BaseModel):
    """One session that passed through the place. Figures cover only its
    readings inside the place, after the sensor's warm-up."""

    session_id: int
    title: str | None
    start_time_local: datetime.datetime | None
    time_of_day: TimeOfDay | None
    sensor_package_name: str | None
    #: Null for a personal recording.
    run_id: int | None
    run_name: str | None
    readings_inside: int
    pm2_5_mean: float
    pm2_5_max: float
    #: Share of its readings inside the place above the WHO 24-hour guideline.
    share_above_who: float


class PlaceStatsOut(BaseModel):
    """Each session counts once: the mean is the mean of session means."""

    sessions: int
    readings: int
    pm2_5_mean: float | None
    pm2_5_lowest_session: float | None
    pm2_5_highest_session: float | None
    share_above_who: float | None
    evidence: Evidence


class TimeOfDayStatsOut(PlaceStatsOut):
    time_of_day: TimeOfDay


class PlaceSummaryOut(PlaceStatsOut):
    runs: int
    personal_sessions: int
    first_date: datetime.date | None
    last_date: datetime.date | None


class PlaceDataOut(BaseModel):
    place: PlaceOut
    date_from: datetime.date | None
    date_to: datetime.date | None
    time_of_day: TimeOfDay | None
    source: SessionSource
    who_pm2_5_guideline: float
    summary: PlaceSummaryOut
    #: Every band is listed, empty ones included, so gaps are visible.
    by_time_of_day: list[TimeOfDayStatsOut]
    #: Newest first, at most sessions_limit of them.
    sessions: list[PlaceSessionOut]
    total_sessions: int
