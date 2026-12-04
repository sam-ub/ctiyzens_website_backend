"""The figures behind an area report: temperatures, air quality, observations."""

from __future__ import annotations

import statistics
from typing import Any

import shapely
from shapely.geometry import Point

from app.modules.detty_december.areas import Area, area_out
from app.modules.detty_december.dataset import Dataset, Site, area_stats, cells_inside
from app.modules.detty_december.schemas import (
    AreaKind,
    AreaObservationsOut,
    MonthOut,
    RankOut,
    ReportOut,
    SiteOut,
    SiteSummaryOut,
    TempLayerOut,
    TempYearOut,
)

WHO_PM25 = 15.0
WHO_PM10 = 45.0
NEARBY_SITES = 3
NEARBY_KM = 10.0
#: The festive month the programme is about, in the monitors' year.
DECEMBER = "2025-12"
LABELS = {"lst": "Land surface temperature", "air": "Average air temperature"}


def _r(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def temperature(data: Dataset, area: Area, layer: str) -> TempLayerOut:
    grid = data.grid(layer)
    cells = cells_inside(grid, area.geometry)
    stats = area_stats(grid, cells) if cells else [None] * len(grid.years)
    years = [
        TempYearOut(
            year=s["year"],
            mean=_r(s["mean"]),
            min=_r(s["min"]),
            max=_r(s["max"]),
            p90=_r(s["p90"]),
            lagos_mean=_r(s["lagos_mean"]),
            vs_lagos=_r(s["vs_lagos"]),
            share_of_lagos_cooler=_r(s["share_of_lagos_cooler"], 3),
            coverage=_r(s["coverage"], 3),
            cells=s["cells"],
            hottest=(_r(s["hottest"][0], 6), _r(s["hottest"][1], 6)),
        )
        if s
        else None
        for s in stats
    ]
    present = [y for y in years if y is not None]
    rank = None
    if area.kind is AreaKind.LGA and stats and stats[-1]:
        position, total = data.lga_rank(layer, len(stats) - 1, stats[-1]["mean"])
        rank = RankOut(rank=position, of=total)
    first, last = (stats_of(stats, 0), stats_of(stats, -1))
    return TempLayerOut(
        layer=layer,
        label=LABELS[layer],
        cell_m=round(grid.cell_size) if layer == "lst" else 550,
        single_cell=bool(cells and cells.fallback),
        years=years,
        change=_r(last["mean"] - first["mean"]) if first and last and first is not last else None,
        mean_vs_lagos=_r(_mean([y.vs_lagos for y in present])),
        rank_latest=rank,
    )


def stats_of(stats: list[dict[str, Any] | None], end: int) -> dict[str, Any] | None:
    """The first (end=0) or last (end=-1) year with data."""
    ordered = stats if end == 0 else list(reversed(stats))
    return next((s for s in ordered if s), None)


def months(site: Site) -> list[MonthOut]:
    return [MonthOut(month=m, pm1=_r(p1), pm25=_r(p25), pm10=_r(p10)) for m, p1, p25, p10 in site.monthly]


def site_summary(site: Site, *, inside: bool, distance_km: float | None) -> SiteSummaryOut:
    pm1 = [r[1] for r in site.daily if r[1] is not None]
    pm25 = [r[2] for r in site.daily if r[2] is not None]
    pm10 = [r[3] for r in site.daily if r[3] is not None]
    december = [r[2] for r in site.daily if r[2] is not None and r[0].startswith(DECEMBER)]
    rest = [r[2] for r in site.daily if r[2] is not None and not r[0].startswith(DECEMBER)]
    monthly = months(site)
    with_pm25 = [m for m in monthly if m.pm25 is not None]
    return SiteSummaryOut(
        id=site.id,
        name=site.name,
        lat=site.lat,
        lon=site.lon,
        inside=inside,
        distance_km=_r(distance_km, 1),
        days=len(site.daily),
        first_day=site.daily[0][0] if site.daily else None,
        last_day=site.daily[-1][0] if site.daily else None,
        pm1_mean=_r(_mean(pm1), 1),
        pm25_mean=_r(_mean(pm25), 1),
        pm10_mean=_r(_mean(pm10), 1),
        december_pm25=_r(_mean(december), 1),
        rest_pm25=_r(_mean(rest), 1),
        days_over_who_pm25=sum(1 for v in pm25 if v > WHO_PM25),
        days_over_who_pm10=sum(1 for v in pm10 if v > WHO_PM10),
        worst_month=max(with_pm25, key=lambda m: m.pm25) if with_pm25 else None,
        unusual=site.unusual,
        monthly=monthly,
    )


def site_out(site: Site) -> SiteOut:
    pm25 = site.pm25_values()
    return SiteOut(
        id=site.id,
        name=site.name,
        lat=site.lat,
        lon=site.lon,
        days=len(site.daily),
        first_day=site.daily[0][0] if site.daily else None,
        last_day=site.daily[-1][0] if site.daily else None,
        pm25_mean=_r(_mean(pm25), 1),
        unusual=site.unusual,
    )


def sites_for(data: Dataset, area: Area) -> tuple[str, list[SiteSummaryOut]]:
    located = [s for s in data.sites.values() if s.located]
    inside = [s for s in located if area.geometry.covers(Point(s.lon, s.lat))]
    if inside:
        return "inside", [site_summary(s, inside=True, distance_km=None) for s in sorted(inside, key=lambda s: s.name)]
    centre = area.geometry.representative_point()
    near = sorted(
        ((data.distance_km((centre.y, centre.x), (s.lat, s.lon)), s) for s in located),
        key=lambda item: item[0],
    )
    near = [(d, s) for d, s in near if d <= NEARBY_KM][:NEARBY_SITES]
    if not near:
        return "none", []
    return "nearby", [site_summary(s, inside=False, distance_km=d) for d, s in near]


def build(data: Dataset, area: Area, observations: AreaObservationsOut | None) -> ReportOut:
    shapely.prepare(area.geometry)
    scope, sites = sites_for(data, area)
    return ReportOut(
        area=area_out(data, area),
        lst=temperature(data, area, "lst"),
        air=temperature(data, area, "air"),
        sites_scope=scope,
        sites=sites,
        observations=observations,
        who_pm25=WHO_PM25,
        who_pm10=WHO_PM10,
    )
