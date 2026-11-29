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


class ScopingFeatureOut(BaseModel):
    """One feature a Cityzen can tag in the app, with how often it was tagged."""

    key: str  # lower case, e.g. "waste management"
    label: str  # for display, e.g. "Waste management"
    count: int


class ScopingObservationOut(BaseModel):
    """A Spotteron (Cityzens app) observation inside the city's box."""

    id: int  # spotteron_api.root_id
    lat: float
    lon: float
    spotted_at: datetime.datetime | None
    description: str | None
    image_url: str | None
    #: Feature keys (ScopingFeatureOut.key) tagged as positive / negative.
    positive: list[str]
    negative: list[str]


class ScopingObservationsOut(BaseModel):
    city: str
    #: Observations spotted on or after this day are included.
    since: datetime.date
    #: Every feature seen in the city, most tagged first.
    positive_features: list[ScopingFeatureOut]
    negative_features: list[ScopingFeatureOut]
    observations: list[ScopingObservationOut]


class ObservationSideOut(BaseModel):
    """What a Cityzen noted on the positive or the negative side."""

    features: list[str]  # display labels, e.g. "Waste management"
    aspects: list[str]  # e.g. "Bad smells", "Shade / Thermal comfort"
    note: str | None


class ObservationRunOut(BaseModel):
    id: int
    name: str | None
    date: datetime.date | None
    public_slug: str


class ScopingObservationDetailOut(BaseModel):
    """One observation in full, for the Scoping view's side panel. The
    Cityzen who spotted it is left out: the data portal is public."""

    id: int
    lat: float
    lon: float
    spotted_at: datetime.datetime | None
    #: "urbanbetter hub activity", "self-organised activity", "part of project / event".
    observation_type: str | None
    description: str | None
    photos: list[str]
    voice_notes: list[str]
    positive: ObservationSideOut
    negative: ObservationSideOut
    #: The published Cityzens run it was logged on, if any.
    run: ObservationRunOut | None


class RunStaticSensorOut(BaseModel):
    """A fixed sensor near a run's route, with its hourly readings around the run."""

    id: str  # "<network>:<external id>"
    network: str
    name: str
    kind: str
    provider: str
    lat: float
    lon: float
    #: Closest distance to the route, km.
    distance_km: float
    #: Mean of its hourly readings while the run was on, µg/m³.
    avg: float | None
    #: [local time of the hour's middle (no offset, like the run's readings), PM2.5].
    hours: list[tuple[str, float]]


class RunStaticOut(BaseModel):
    """Fixed (OpenAQ, AirQo) sensors within `radius_km` of a run's route, on the run's day."""

    run_id: int
    radius_km: float
    #: The run's first and last reading, local time without an offset.
    window_start: str | None
    window_end: str | None
    utc_offset_minutes: int | None
    #: Mean of the fixed sensors' hourly averages while the run was on.
    avg_during_run: float | None
    #: [local time of the hour's middle, mean PM2.5 across sensors, sensors averaged].
    hourly: list[tuple[str, float, int]]
    sensors: list[RunStaticSensorOut]
    notes: list[str]


class HourOfDayOut(BaseModel):
    sensor_id: str
    #: 24 values, 00:00 to 23:00 local time; null where there is no data.
    hours: list[float | None]
