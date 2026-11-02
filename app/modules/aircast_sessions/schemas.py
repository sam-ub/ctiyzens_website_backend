"""
Response shapes for the data portal's "All sensor data" tab.
"""
import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.modules.runs.schemas import SessionReadingsOut


class TimeOfDay(StrEnum):
    """Local start hour bands: morning 06–10, day 10–16, evening 16–20, night 20–06."""

    MORNING = "morning"
    DAY = "day"
    EVENING = "evening"
    NIGHT = "night"


class AircastSessionOut(BaseModel):
    id: int
    title: str | None
    start_time_local: datetime.datetime | None
    end_time_local: datetime.datetime | None
    city: str | None
    sensor_package_name: str | None
    measurements_count: int | None
    pm2_5_average_value: float | None
    #: One representative point for the session (where it started).
    latitude: float | None
    longitude: float | None
    #: The run the session belongs to, or null for a personal recording.
    run_id: int | None


class AircastSessionsOut(BaseModel):
    sessions: list[AircastSessionOut]
    total: int
    limit: int
    offset: int = Field(ge=0)


class SessionCityOut(BaseModel):
    #: Normalised key to pass back as `city` ("addis ababa").
    key: str
    label: str
    sessions: int


class AircastSessionReadingsOut(BaseModel):
    """Same shape as `RunReadingsOut`, for one session."""

    session_id: int
    #: The run the session belongs to, or null for a personal recording.
    run_id: int | None
    sessions: list[SessionReadingsOut]
    readings_total: int
    readings_returned: int
    limit: int
    offset: int = Field(ge=0)
    per_session: int | None = None
