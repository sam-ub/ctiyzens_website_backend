"""Turning a visitor's choice (an LGA, a place, a drawn shape...) into an area,
and searching for one."""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass

import shapely
from shapely.geometry import mapping, shape
from shapely.geometry.base import BaseGeometry

from app.core.exceptions import AppError, NotFoundError, ServiceUnavailableError
from app.modules.detty_december.dataset import Dataset
from app.modules.detty_december.schemas import (
    AreaKind,
    AreaOut,
    AreaQuery,
    SearchResultOut,
)
from app.modules.places import nominatim

logger = logging.getLogger(__name__)

#: Largest shape a visitor can ask about (Lagos State is about 3,600 km²).
MAX_AREA_KM2 = 4000.0
MAX_VERTICES = 2000
MAX_RESULTS = 8
OSM_CACHE_SIZE = 500
_osm_cache: OrderedDict[str, list[SearchResultOut]] = OrderedDict()


class AreaError(AppError):
    """A shape we can't report on (malformed, too big, outside Lagos)."""


@dataclass(frozen=True)
class Area:
    kind: AreaKind
    id: str | None
    name: str
    geometry: BaseGeometry  # WGS84
    radius_m: int | None = None


def normalize(text: str) -> str:
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", plain.lower()).strip()


def _shape(raw: dict) -> BaseGeometry:
    if not isinstance(raw, dict) or raw.get("type") not in ("Polygon", "MultiPolygon"):
        raise AreaError("The shape must be a GeoJSON Polygon or MultiPolygon.")
    try:
        geometry = shape(raw)
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        raise AreaError("The shape could not be read.") from exc
    if shapely.get_num_coordinates(geometry) > MAX_VERTICES:
        raise AreaError("The shape has too many points. Draw a simpler one.")
    if geometry.is_empty:
        raise AreaError("The shape is empty.")
    minx, miny, maxx, maxy = geometry.bounds
    if not (-180 <= minx <= maxx <= 180 and -90 <= miny <= maxy <= 90):
        raise AreaError("The shape's coordinates must be longitude and latitude.")
    return shapely.make_valid(geometry)


def resolve(data: Dataset, query: AreaQuery) -> Area:
    if query.lga is not None:
        lga = data.lgas.get(query.lga)
        if lga is None:
            raise NotFoundError("LGA not found.")
        area = Area(AreaKind.LGA, lga.id, lga.name, lga.geometry)
    elif query.place is not None:
        place = data.places.get(query.place)
        if place is None:
            raise NotFoundError("Place not found.")
        area = Area(
            AreaKind.PLACE, place.id, place.name, data.circle(place.lat, place.lon, query.radius_m), query.radius_m
        )
    elif query.site is not None:
        site = data.sites.get(query.site)
        if site is None:
            raise NotFoundError("Air-quality site not found.")
        if not site.located:
            raise AreaError("This site has no location in the dataset.")
        area = Area(
            AreaKind.SITE, site.id, site.name, data.circle(site.lat, site.lon, query.radius_m), query.radius_m
        )
    elif query.point is not None:
        lat, lon = query.point
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise AreaError("The point must be [latitude, longitude].")
        name = query.name or f"{lat:.4f}, {lon:.4f}"
        area = Area(AreaKind.POINT, None, name, data.circle(lat, lon, query.radius_m), query.radius_m)
    else:
        area = Area(AreaKind.SHAPE, None, query.name or "Drawn area", _shape(query.geometry or {}))

    size = data.area_km2(area.geometry)
    if size > MAX_AREA_KM2:
        raise AreaError(f"That area is about {size:,.0f} km². Choose one under {MAX_AREA_KM2:,.0f} km².")
    if not area.geometry.intersects(data.lagos_outline):
        raise AreaError("That area is outside Lagos State. This explorer covers Lagos only.")
    return area


def area_out(data: Dataset, area: Area) -> AreaOut:
    geometry = area.geometry
    inside = geometry.intersection(data.lagos_outline)
    centre = geometry.representative_point() if not geometry.centroid.within(geometry) else geometry.centroid
    minx, miny, maxx, maxy = geometry.bounds
    total = data.area_km2(geometry)
    return AreaOut(
        kind=area.kind,
        id=area.id,
        name=area.name,
        area_km2=round(total, 2),
        centroid=(round(centre.y, 6), round(centre.x, 6)),
        bounds=((round(miny, 6), round(minx, 6)), (round(maxy, 6), round(maxx, 6))),
        geometry=json.loads(json.dumps(mapping(shapely.set_precision(geometry, 1e-6)))),
        share_in_lagos=round(min(1.0, data.area_km2(inside) / total) if total else 0.0, 3),
        radius_m=area.radius_m,
    )


# ------------------------------------------------------------------ search


def _local(data: Dataset, query: str) -> list[SearchResultOut]:
    needle = normalize(query)
    if not needle:
        return []
    scored: list[tuple[int, str, SearchResultOut]] = []

    def consider(name: str, result: SearchResultOut) -> None:
        hay = normalize(name)
        if hay.startswith(needle):
            scored.append((0, hay, result))
        elif f" {needle}" in f" {hay}":
            scored.append((1, hay, result))
        elif needle in hay:
            scored.append((2, hay, result))

    for lga in data.lgas.values():
        centre = lga.geometry.representative_point()
        consider(lga.name, SearchResultOut(kind="lga", id=lga.id, name=lga.name, detail="Local Government Area", lat=centre.y, lon=centre.x))
    for place in data.places.values():
        consider(place.name, SearchResultOut(kind="place", id=place.id, name=place.name, detail=place.kind.capitalize(), lat=place.lat, lon=place.lon))
    for site in data.sites.values():
        if site.located:
            consider(site.name, SearchResultOut(kind="site", id=site.id, name=site.name, detail="Air-quality site", lat=site.lat, lon=site.lon))
    scored.sort(key=lambda item: (item[0], len(item[1])))
    return [result for _, _, result in scored[:MAX_RESULTS]]


async def _osm(data: Dataset, query: str) -> list[SearchResultOut]:
    key = normalize(query)
    if key in _osm_cache:
        _osm_cache.move_to_end(key)
        return _osm_cache[key]
    found = await nominatim.search(f"{query.strip()}, Lagos", country_code="ng")
    results = []
    for place in found:
        geometry = shape(json.loads(place.geojson))
        if not geometry.intersects(data.lagos_outline):
            continue
        point = geometry.representative_point()
        outline = json.loads(place.geojson) if geometry.geom_type in ("Polygon", "MultiPolygon") else None
        detail = ", ".join(part.strip() for part in place.display_name.split(",")[1:3]) or "OpenStreetMap"
        results.append(
            SearchResultOut(kind="osm", id=None, name=place.name, detail=detail, lat=point.y, lon=point.x, geometry=outline)
        )
    _osm_cache[key] = results
    while len(_osm_cache) > OSM_CACHE_SIZE:
        _osm_cache.popitem(last=False)
    return results


async def search(data: Dataset, query: str) -> list[SearchResultOut]:
    local = _local(data, query)
    if len(local) >= 3 or len(normalize(query)) < 3:
        return local
    try:
        found = await _osm(data, query)
    except ServiceUnavailableError:
        logger.warning("Detty December search fell back to local results for %r", query)
        return local
    names = {normalize(r.name) for r in local}
    return (local + [r for r in found if normalize(r.name) not in names])[:MAX_RESULTS]
