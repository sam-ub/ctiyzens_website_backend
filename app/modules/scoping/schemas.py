"""Schemas for the data portal's Scoping view (open, fixed sensors)."""

import datetime

from pydantic import BaseModel


class ScopingCityRef(BaseModel):
    key: str
    name: str
    country: str
    lat: float
    lon: float
    zoom: int


class ScopingNetworkOut(BaseModel):
    key: str  # "openaq" | "airqo"
    name: str
    sensors: int
    note: str | None = None


class ScopingSensorOut(BaseModel):
    id: str  # "<network>:<external id>"
    network: str
    name: str
    lat: float
    lon: float
    kind: str  # "reference" | "low-cost"
    provider: str
    last_seen: str | None
    #: [ISO date, daily mean PM2.5 µg/m³], oldest first, up to a year.
    days: list[tuple[str, float]]


class ScopingRunOut(BaseModel):
    id: int
    name: str | None
    date: datetime.date | None
    public_slug: str
    #: [lat, lon] points along the route (sampled).
    path: list[tuple[float, float]]


class ScopingCityOut(BaseModel):
    city: ScopingCityRef
    generated_at: datetime.datetime
    networks: list[ScopingNetworkOut]
    sensors: list[ScopingSensorOut]
    runs: list[ScopingRunOut]


class HourOfDayOut(BaseModel):
    sensor_id: str
    #: 24 values, 00:00 to 23:00 local time; null where there is no data.
    hours: list[float | None]
