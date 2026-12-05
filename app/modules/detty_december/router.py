"""
Detty December: public explorer of heat (land surface and air temperature,
2000-2025) and air quality (PM monitors, 2025-2026) across Lagos State.
No sign-in. Data is a fixed snapshot bundled with the app (see dataset.py).

- GET  /detty-december/overview          Lagos per year, LGAs, sites, places
- GET  /detty-december/lgas              LGA outlines (GeoJSON)
- GET  /detty-december/observations      Cityzens app observations in Lagos
- GET  /detty-december/search?q=         LGAs, places, sites, then OpenStreetMap
- GET  /detty-december/sites/{id}        one site's daily and monthly series
- GET  /detty-december/point?lat=&lon=   both temperatures under one point (map hover)
- POST /detty-december/report            figures for an area
- POST /detty-december/report/insight    the AI explanation of those figures
- POST /detty-december/chat              questions about this data only
"""

from __future__ import annotations

import asyncio
import json
import logging
from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Query, Request
from shapely.geometry.base import BaseGeometry

from app.core.deps import DbSession
from app.core.exceptions import NotFoundError
from app.modules.detty_december import areas, chat, insight, observations, report
from app.modules.detty_december.dataset import DATA_DIR, YEARS, get_dataset
from app.modules.detty_december.ratelimit import (
    chat_limiter,
    insight_limiter,
    visitor_of,
)
from app.modules.detty_december.schemas import (
    AreaQuery,
    ChatReplyOut,
    ChatRequest,
    InsightOut,
    InsightRequest,
    LagosYearOut,
    LgaOut,
    OverviewOut,
    PlaceOut,
    PointOut,
    ReportOut,
    SearchResultOut,
    SiteSeriesOut,
)
from app.modules.scoping.schemas import ScopingObservationsOut

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/detty-december", tags=["detty-december"])

ATTRIBUTION = (
    "Temperature and air-quality data: Detty December programme. "
    "LGA boundaries: geoBoundaries (CC BY 4.0). Observations: Cityzens app."
)


async def _data():
    # The first call loads the grids (~0.5 s); keep it off the event loop.
    return await asyncio.to_thread(get_dataset)


async def _observations_for(db, outline: BaseGeometry) -> ScopingObservationsOut | None:
    try:
        return await observations.lagos_observations(db, outline)
    except Exception:  # the report still works without them
        logger.exception("Detty December: could not read observations")
        await db.rollback()
        return None


@lru_cache(maxsize=1)
def _lga_geojson() -> dict[str, Any]:
    return json.loads((DATA_DIR / "lgas.geojson").read_text())


@router.get("/overview", response_model=OverviewOut)
async def overview():
    data = await _data()
    stats = await asyncio.to_thread(lambda: data.lga_stats)
    latest = len(YEARS) - 1
    lgas = []
    for lga in sorted(data.lgas.values(), key=lambda l: l.name):
        lst = stats[lga.id]["lst"][latest] if stats[lga.id]["lst"] else None
        air = stats[lga.id]["air"][latest] if stats[lga.id]["air"] else None
        centre = lga.geometry.representative_point()
        lgas.append(
            LgaOut(
                id=lga.id,
                name=lga.name,
                area_km2=round(lga.area_km2, 1),
                centroid=(round(centre.y, 5), round(centre.x, 5)),
                lst_latest=round(lst["mean"], 2) if lst else None,
                air_latest=round(air["mean"], 2) if air else None,
                lst_rank=data.lga_rank("lst", latest, lst["mean"])[0] if lst else None,
            )
        )
    return OverviewOut(
        years=list(YEARS),
        lagos=[
            LagosYearOut(
                year=year,
                lst_mean=round(data.lst.lagos[i]["mean"], 2),
                lst_min=round(data.lst.lagos[i]["min"], 2),
                lst_max=round(data.lst.lagos[i]["max"], 2),
                air_mean=round(data.air.lagos[i]["mean"], 2),
            )
            for i, year in enumerate(YEARS)
        ],
        lgas=lgas,
        sites=[report.site_out(s) for s in sorted(data.sites.values(), key=lambda s: s.name)],
        places=[PlaceOut(id=p.id, name=p.name, kind=p.kind, lat=p.lat, lon=p.lon) for p in data.places.values()],
        attribution=ATTRIBUTION,
    )


@router.get("/lgas")
async def lga_outlines():
    return await asyncio.to_thread(_lga_geojson)


@router.get("/observations", response_model=ScopingObservationsOut)
async def lagos_observations(db: DbSession):
    data = await _data()
    return await observations.lagos_observations(db, data.lagos_outline)


@router.get("/search", response_model=list[SearchResultOut])
async def search(q: str = Query(min_length=1, max_length=80)):
    return await areas.search(await _data(), q)


@router.get("/sites/{site_id}", response_model=SiteSeriesOut)
async def site_series(site_id: str):
    data = await _data()
    site = data.sites.get(site_id)
    if site is None:
        raise NotFoundError("Air-quality site not found.")
    return SiteSeriesOut(
        id=site.id,
        name=site.name,
        lat=site.lat,
        lon=site.lon,
        unusual=site.unusual,
        daily=list(site.daily),
        monthly=report.months(site),
    )


@router.get("/point", response_model=PointOut)
async def point(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180)):
    """What the map shows under the pointer: the cell values, every year."""
    data = await _data()
    lga = data.lga_at(lon, lat)

    def rounded(values: list[float | None]) -> list[float | None]:
        return [round(v, 2) if v is not None else None for v in values]

    return PointOut(
        lat=lat,
        lon=lon,
        lga_id=lga.id if lga else None,
        lga_name=lga.name if lga else None,
        years=list(YEARS),
        lst=rounded(data.lst.values_at(lon, lat)),
        air=rounded(data.air.values_at(lon, lat)),
    )


async def _report(db, query: AreaQuery) -> ReportOut:
    data = await _data()
    area = await asyncio.to_thread(areas.resolve, data, query)
    lagos_obs = await _observations_for(db, data.lagos_outline)
    obs = observations.in_area(lagos_obs, area.geometry) if lagos_obs is not None else None
    return await asyncio.to_thread(report.build, data, area, obs)


@router.post("/report", response_model=ReportOut)
async def area_report(query: AreaQuery, db: DbSession):
    return await _report(db, query)


@router.post("/report/insight", response_model=InsightOut)
async def area_insight(body: InsightRequest, request: Request, db: DbSession):
    figures = await _report(db, body)
    hit = insight.cached(figures, body.locale)
    if hit:
        return hit
    insight_limiter.hit(visitor_of(request))
    return await insight.explain(figures, body.locale)


@router.post("/chat", response_model=ChatReplyOut)
async def ask(body: ChatRequest, request: Request, db: DbSession):
    chat_limiter.hit(visitor_of(request))
    data = await _data()
    lagos_obs = await _observations_for(db, data.lagos_outline)

    def area_observations(area):
        return observations.in_area(lagos_obs, area.geometry) if lagos_obs is not None else None

    return await chat.chat(data, body, area_observations if lagos_obs is not None else None)


async def warm() -> None:
    """Load the grids and LGA figures at start-up, off the request path."""
    data = await asyncio.to_thread(get_dataset)
    await asyncio.to_thread(lambda: data.lga_stats)
    await asyncio.to_thread(lambda: (data.lst.lagos, data.air.lagos))
