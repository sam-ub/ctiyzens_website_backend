"""
Place search against OpenStreetMap's Nominatim.

Nominatim's usage policy: at most one request a second, an identifying
User-Agent, and cached results. Requests are spaced through one lock for the
whole process; caching is the places table's job (see service.py).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import settings
from app.core.exceptions import ServiceUnavailableError

logger = logging.getLogger(__name__)

SPACING_S = 1.1
MAX_RESULTS = 5
# ~10 m. Official outlines can carry thousands of points; this is invisible
# at street level and keeps the point-in-outline search fast.
POLYGON_THRESHOLD_DEG = 0.0001
# A place OSM only has as a point (many neighbourhoods) is searched as a
# circle this wide; a street or path as a band this wide either side.
POINT_RADIUS_M = 1000
LINE_RADIUS_M = 100
AREA_TYPES = {"Polygon", "MultiPolygon"}

_lock = asyncio.Lock()
_last_request = 0.0


@dataclass(frozen=True)
class NominatimPlace:
    osm_type: str
    osm_id: int
    name: str
    display_name: str
    kind: str | None
    admin_level: int | None
    importance: float | None
    country_code: str | None
    # GeoJSON geometry, as a JSON string for ST_GeomFromGeoJSON.
    geojson: str
    # None when the shape is already an outline.
    radius_m: int | None


def search_radius_m(geometry_type: str) -> int | None:
    if geometry_type in AREA_TYPES:
        return None
    if geometry_type == "Point":
        return POINT_RADIUS_M
    return LINE_RADIUS_M


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_results(payload: Any) -> list[NominatimPlace]:
    """Nominatim jsonv2 results -> places. Results without a shape are dropped."""
    if not isinstance(payload, list):
        return []
    places: list[NominatimPlace] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        geometry = item.get("geojson")
        osm_id = _int_or_none(item.get("osm_id"))
        if not isinstance(geometry, dict) or not geometry.get("type") or osm_id is None:
            continue
        display_name = str(item.get("display_name") or "").strip()
        name = str(item.get("name") or "").strip() or display_name.split(",")[0].strip()
        if not name:
            continue
        category, place_type = item.get("category"), item.get("type")
        address = item.get("address") if isinstance(item.get("address"), dict) else {}
        extratags = item.get("extratags") if isinstance(item.get("extratags"), dict) else {}
        importance = item.get("importance")
        country_code = str(address.get("country_code") or "").strip().lower()
        places.append(
            NominatimPlace(
                osm_type=str(item.get("osm_type") or ""),
                osm_id=osm_id,
                name=name,
                display_name=display_name or name,
                kind=f"{category}:{place_type}" if category and place_type else None,
                admin_level=_int_or_none(extratags.get("admin_level")),
                importance=float(importance) if isinstance(importance, (int, float)) else None,
                country_code=country_code[:2] or None,
                geojson=json.dumps(geometry, separators=(",", ":")),
                radius_m=search_radius_m(str(geometry["type"])),
            )
        )
    return places


async def _wait_turn() -> None:
    global _last_request
    async with _lock:
        wait = _last_request + SPACING_S - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        _last_request = time.monotonic()


async def search(
    query: str,
    *,
    country_code: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> list[NominatimPlace]:
    params = {
        "q": query,
        "format": "jsonv2",
        "limit": str(MAX_RESULTS),
        "polygon_geojson": "1",
        "polygon_threshold": str(POLYGON_THRESHOLD_DEG),
        "addressdetails": "1",
        "extratags": "1",
        "accept-language": "en",
    }
    if country_code:
        params["countrycodes"] = country_code
    headers = {"User-Agent": f"Cityzens/1.0 (+{settings.FRONTEND_URL})"}

    await _wait_turn()
    try:
        if client is None:
            async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0)) as own:
                response = await own.get(settings.NOMINATIM_URL, params=params, headers=headers)
        else:
            response = await client.get(settings.NOMINATIM_URL, params=params, headers=headers)
        response.raise_for_status()
        return parse_results(response.json())
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Nominatim search failed for %r: %s", query, exc)
        raise ServiceUnavailableError(
            "Place search is unavailable right now. Try again shortly."
        ) from exc
