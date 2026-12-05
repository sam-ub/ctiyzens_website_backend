"""Schemas for the public Detty December explorer (/detty-december)."""

from __future__ import annotations

import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

Layer = Literal["lst", "air"]


class AreaKind(StrEnum):
    LGA = "lga"
    PLACE = "place"
    SITE = "site"
    POINT = "point"
    SHAPE = "shape"


# ------------------------------------------------------------------ requests


class AreaQuery(BaseModel):
    """Which area to report on. Exactly one of lga, place, site, point or
    geometry; `radius_m` applies to place, site and point."""

    lga: str | None = Field(default=None, max_length=60)
    place: str | None = Field(default=None, max_length=120)
    site: str | None = Field(default=None, max_length=120)
    #: [lat, lon]
    point: tuple[float, float] | None = None
    #: GeoJSON Polygon or MultiPolygon (WGS84), e.g. a shape drawn on the map.
    geometry: dict[str, Any] | None = None
    #: Optional display name for a point or shape (e.g. a search result).
    name: str | None = Field(default=None, max_length=120)
    radius_m: int = Field(default=1000, ge=200, le=5000)

    @model_validator(mode="after")
    def one_area(self) -> AreaQuery:
        given = [v for v in (self.lga, self.place, self.site, self.point, self.geometry) if v is not None]
        if len(given) != 1:
            raise ValueError("Give exactly one of lga, place, site, point or geometry.")
        return self


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)
    #: The area the visitor has open, so "here" means something.
    area: AreaQuery | None = None
    locale: str = Field(default="en", pattern="^(en|es|fr)$")


class InsightRequest(AreaQuery):
    locale: str = Field(default="en", pattern="^(en|es|fr)$")


# ------------------------------------------------------------------ responses


class AreaOut(BaseModel):
    kind: AreaKind
    id: str | None
    name: str
    area_km2: float
    #: [lat, lon]
    centroid: tuple[float, float]
    #: [[south, west], [north, east]]
    bounds: tuple[tuple[float, float], tuple[float, float]]
    geometry: dict[str, Any]
    #: Share (0-1) of the area inside Lagos State.
    share_in_lagos: float
    radius_m: int | None = None


class TempYearOut(BaseModel):
    year: int
    mean: float
    min: float
    max: float
    p90: float
    lagos_mean: float
    #: The area's mean minus the Lagos mean.
    vs_lagos: float
    #: Share (0-1) of all Lagos cells cooler than the area's mean.
    share_of_lagos_cooler: float
    #: Share (0-1) of the area's cells with data.
    coverage: float
    cells: int
    #: [lat, lon] of the hottest cell.
    hottest: tuple[float, float]


class RankOut(BaseModel):
    """Only for LGAs: 1 is the hottest of the 20."""

    rank: int
    of: int


class TempLayerOut(BaseModel):
    layer: Layer
    label: str
    #: Size of one grid cell, in metres (about, for the air layer).
    cell_m: int
    #: True when the area is smaller than one cell and the cell under it is used.
    single_cell: bool
    years: list[TempYearOut | None]
    #: Latest year minus first year, both with data.
    change: float | None
    #: Average gap to the Lagos mean across the years with data.
    mean_vs_lagos: float | None
    rank_latest: RankOut | None = None


class MonthOut(BaseModel):
    month: str  # YYYY-MM
    pm1: float | None
    pm25: float | None
    pm10: float | None


class SiteSummaryOut(BaseModel):
    id: str
    name: str
    lat: float | None
    lon: float | None
    inside: bool
    #: From the area's centre, for nearby (not inside) sites.
    distance_km: float | None
    days: int
    first_day: str | None
    last_day: str | None
    pm1_mean: float | None
    pm25_mean: float | None
    pm10_mean: float | None
    #: December 2025 average PM2.5, and every other day's.
    december_pm25: float | None
    rest_pm25: float | None
    days_over_who_pm25: int
    days_over_who_pm10: int
    worst_month: MonthOut | None
    #: Mean PM2.5 far above every other site: shown as delivered, but flagged.
    unusual: bool
    monthly: list[MonthOut]


class FeatureCountOut(BaseModel):
    key: str
    label: str
    count: int


class AreaObservationsOut(BaseModel):
    total: int
    positive: list[FeatureCountOut]
    negative: list[FeatureCountOut]
    #: Observation ids inside the area (ScopingObservationOut ids).
    ids: list[int]


class ReportOut(BaseModel):
    area: AreaOut
    lst: TempLayerOut
    air: TempLayerOut
    #: "inside": sites in the area; "nearby": none inside, nearest shown.
    sites_scope: Literal["inside", "nearby", "none"]
    sites: list[SiteSummaryOut]
    #: None when observations could not be read.
    observations: AreaObservationsOut | None
    who_pm25: float = 15.0
    who_pm10: float = 45.0


class LagosYearOut(BaseModel):
    year: int
    lst_mean: float
    lst_min: float
    lst_max: float
    air_mean: float


class LgaOut(BaseModel):
    id: str
    name: str
    area_km2: float
    #: [lat, lon]
    centroid: tuple[float, float]
    lst_latest: float | None
    air_latest: float | None
    lst_rank: int | None


class SiteOut(BaseModel):
    id: str
    name: str
    lat: float | None
    lon: float | None
    days: int
    first_day: str | None
    last_day: str | None
    pm25_mean: float | None
    unusual: bool


class PlaceOut(BaseModel):
    id: str
    name: str
    kind: str
    lat: float
    lon: float


class OverviewOut(BaseModel):
    years: list[int]
    lagos: list[LagosYearOut]
    lgas: list[LgaOut]
    sites: list[SiteOut]
    places: list[PlaceOut]
    who_pm25: float = 15.0
    who_pm10: float = 45.0
    attribution: str


class SearchResultOut(BaseModel):
    kind: Literal["lga", "place", "site", "osm"]
    id: str | None
    name: str
    detail: str
    lat: float
    lon: float
    #: GeoJSON outline, for OpenStreetMap results that have one.
    geometry: dict[str, Any] | None = None


class PointOut(BaseModel):
    lat: float
    lon: float
    lga_id: str | None
    lga_name: str | None
    years: list[int]
    #: °C per year of the one cell under the point; None where there is no value.
    lst: list[float | None]
    air: list[float | None]


class SiteSeriesOut(BaseModel):
    id: str
    name: str
    lat: float | None
    lon: float | None
    unusual: bool
    #: [date, pm1, pm25, pm10], as delivered.
    daily: list[tuple[str, float | None, float | None, float | None]]
    monthly: list[MonthOut]


class InsightSectionOut(BaseModel):
    title: str
    body: str


class InsightOut(BaseModel):
    headline: str
    sections: list[InsightSectionOut]
    caveats: list[str]
    #: "ai" when written by the model, "template" when it fell back.
    source: Literal["ai", "template"]
    generated_at: datetime.datetime


class ChatAction(BaseModel):
    """A button under a chat answer: open a report or fly the map somewhere."""

    kind: Literal["open_lga", "open_site", "open_place"]
    id: str
    label: str


class ChatReplyOut(BaseModel):
    message: str
    actions: list[ChatAction] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
