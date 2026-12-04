"""Cityzens app observations across Lagos State, for the map's tick boxes and
the area report. Every observation ever made in Lagos is included (Scoping
limits itself to 24 months; this programme asked for all of them).

Read from spotteron_api through its point index and kept in memory for a few
minutes, so a busy page does not query the database for every report.
"""

from __future__ import annotations

import asyncio
import datetime
import time
from collections import Counter
from types import SimpleNamespace

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry
from sqlalchemy import func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.spotteron import SpotteronApi, observation_point
from app.modules.detty_december.schemas import AreaObservationsOut, FeatureCountOut
from app.modules.scoping.observations import feature_label, summarise
from app.modules.scoping.schemas import ScopingObservationsOut

CACHE_SECONDS = 10 * 60
_cache: tuple[float, ScopingObservationsOut] | None = None
_lock = asyncio.Lock()


async def lagos_observations(db: AsyncSession, outline: BaseGeometry) -> ScopingObservationsOut:
    global _cache
    if _cache and time.monotonic() - _cache[0] < CACHE_SECONDS:
        return _cache[1]
    async with _lock:
        if _cache and time.monotonic() - _cache[0] < CACHE_SECONDS:
            return _cache[1]
        min_lon, min_lat, max_lon, max_lat = outline.bounds
        box = func.ST_MakeEnvelope(min_lon, min_lat, max_lon, max_lat, literal_column("4326"))
        rows = (
            await db.execute(
                select(
                    SpotteronApi.root_id,
                    SpotteronApi.latitude,
                    SpotteronApi.longitude,
                    SpotteronApi.spotted_at,
                    SpotteronApi.description,
                    SpotteronApi.image,
                    SpotteronApi.images_path,
                    SpotteronApi.positive_features_spot,
                    SpotteronApi.negative_features_spot,
                )
                .where(
                    func.ST_Intersects(observation_point(), box),
                    or_(
                        SpotteronApi.positive_features_spot.is_not(None),
                        SpotteronApi.negative_features_spot.is_not(None),
                    ),
                )
                .order_by(SpotteronApi.spotted_at.desc())
            )
        ).all()
        rows = [row for row in rows if _in_outline(row, outline)]
        dates = [row.spotted_at.date() for row in rows if row.spotted_at]
        since = min(dates) if dates else datetime.date.today()
        result = summarise(SimpleNamespace(key="lagos"), since, rows)
        _cache = (time.monotonic(), result)
        return result


def _in_outline(row, outline: BaseGeometry) -> bool:
    if row.latitude is None or row.longitude is None:
        return False
    return bool(shapely.contains_xy(outline, float(row.longitude), float(row.latitude)))


def in_area(observations: ScopingObservationsOut, area: BaseGeometry) -> AreaObservationsOut:
    items = observations.observations
    if items:
        shapely.prepare(area)
        lons = np.array([o.lon for o in items])
        lats = np.array([o.lat for o in items])
        inside = [o for o, hit in zip(items, shapely.contains_xy(area, lons, lats)) if hit]
    else:
        inside = []
    positive: Counter[str] = Counter()
    negative: Counter[str] = Counter()
    for observation in inside:
        positive.update(observation.positive)
        negative.update(observation.negative)

    def counts(counter: Counter[str]) -> list[FeatureCountOut]:
        return [
            FeatureCountOut(key=key, label=feature_label(key), count=count)
            for key, count in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
        ]

    return AreaObservationsOut(
        total=len(inside),
        positive=counts(positive),
        negative=counts(negative),
        ids=[o.id for o in inside],
    )
