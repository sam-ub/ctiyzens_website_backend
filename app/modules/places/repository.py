"""Database operations for cached places and the readings inside them."""

import datetime
from typing import Any

from geoalchemy2 import Geography, Geometry
from sqlalchemy import Row, case, cast, func, literal, select
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import Text

from app.models.aircast import (
    AircastSession,
    AircastSessionMeasurement,
    measurement_point,
)
from app.models.place import Place, PlaceSource
from app.models.run import Run
from app.modules.aircast_sessions.repository import start_time_conditions
from app.modules.aircast_sessions.schemas import TimeOfDay
from app.modules.places.nominatim import NominatimPlace
from app.modules.places.schemas import SessionSource

# WHO 2021 24-hour PM2.5 guideline (µg/m³), the portal's "vs WHO 15".
WHO_PM25_24H = 15.0
# Readings from a sensor's first minutes are left out, as the portal's
# hotspot detection does.
WARMUP = datetime.timedelta(minutes=2)
# A session that only clips the place (a few seconds) is left out: with each
# session counting once, a handful of readings would weigh as much as a walk.
MIN_READINGS_INSIDE = 30


async def get_place(db: AsyncSession, place_id: int) -> Place | None:
    return await db.get(Place, place_id)


async def find_by_search_name(
    db: AsyncSession,
    search_name: str,
    country_code: str | None,
) -> list[Place]:
    # @> (contains) is what the GIN index on search_names serves.
    query = select(Place).where(
        Place.search_names.contains(cast([search_name], ARRAY(Text)))
    )
    if country_code:
        query = query.where(Place.country_code == country_code)
    rows = await db.execute(
        query.order_by(Place.importance.desc().nulls_last(), Place.id)
    )
    return list(rows.scalars().all())


def _search_area(geometry, radius_m: int | None):
    """Always an outline: the shape itself, or a circle/band of radius_m."""
    if radius_m is None:
        # OSM outlines are occasionally self-intersecting.
        return func.ST_Multi(func.ST_CollectionExtract(func.ST_MakeValid(geometry), 3))
    # Buffering as geography makes radius_m real metres, not degrees.
    buffered = func.ST_Buffer(cast(geometry, Geography(srid=4326)), radius_m)
    return func.ST_Multi(cast(buffered, Geometry(srid=4326)))


async def upsert_osm_place(
    db: AsyncSession,
    place: NominatimPlace,
    *,
    search_name: str,
    hub_id: int | None,
) -> None:
    """Save an OSM place, or add search_name to it if it is already saved."""
    # Cast to text: ST_GeomFromGeoJSON also takes json/jsonb, and an untyped
    # parameter would be ambiguous between them.
    geometry = func.ST_SetSRID(func.ST_GeomFromGeoJSON(cast(place.geojson, Text)), 4326)
    statement = insert(Place).values(
        name=place.name,
        display_name=place.display_name,
        search_names=[search_name],
        osm_type=place.osm_type,
        osm_id=place.osm_id,
        kind=place.kind,
        admin_level=place.admin_level,
        importance=place.importance,
        country_code=place.country_code,
        hub_id=hub_id,
        geometry=geometry,
        search_area=_search_area(geometry, place.radius_m),
        radius_m=place.radius_m,
        source=PlaceSource.OSM,
        fetched_at=func.now(),
    )
    existing = Place.__table__.c
    statement = statement.on_conflict_do_update(
        constraint="uq_places_osm",
        set_={
            "search_names": case(
                (
                    literal(search_name) == func.any(existing.search_names),
                    existing.search_names,
                ),
                else_=func.array_append(existing.search_names, search_name),
            ),
            "hub_id": func.coalesce(existing.hub_id, statement.excluded.hub_id),
            "updated_at": func.now(),
        },
    )
    await db.execute(statement)


async def session_stats_in_place(
    db: AsyncSession,
    place_id: int,
    *,
    date_from: datetime.date | None,
    date_to: datetime.date | None,
    time_of_day: TimeOfDay | None,
    source: SessionSource,
) -> list[Row[Any]]:
    """One row per session with readings inside the place, newest first."""
    reading = AircastSessionMeasurement
    session_conditions = start_time_conditions(date_from, date_to, time_of_day)
    if source is SessionSource.RUNS:
        session_conditions.append(AircastSession.run_id.is_not(None))
    elif source is SessionSource.PERSONAL:
        session_conditions.append(AircastSession.run_id.is_(None))

    area = select(Place.search_area).where(Place.id == place_id).scalar_subquery()
    inside = (
        select(reading.session_id, reading.time, reading.pm2_5)
        .join(AircastSession, AircastSession.id == reading.session_id)
        .where(
            func.ST_Intersects(measurement_point(), area),
            reading.pm2_5.is_not(None),
            *session_conditions,
        )
        .cte("inside")
    )
    # Warm-up counts from each session's first reading anywhere, not its
    # first reading inside the place. The primary key serves this.
    first_reading = (
        select(reading.session_id, func.min(reading.time).label("first_time"))
        .where(reading.session_id.in_(select(inside.c.session_id).distinct()))
        .group_by(reading.session_id)
        .cte("first_reading")
    )
    above_who = case((inside.c.pm2_5 > WHO_PM25_24H, 1.0), else_=0.0)
    per_session = (
        select(
            inside.c.session_id,
            func.count().label("readings_inside"),
            func.avg(inside.c.pm2_5).label("pm2_5_mean"),
            func.max(inside.c.pm2_5).label("pm2_5_max"),
            func.avg(above_who).label("share_above_who"),
        )
        .join(first_reading, first_reading.c.session_id == inside.c.session_id)
        .where(inside.c.time >= first_reading.c.first_time + WARMUP)
        .group_by(inside.c.session_id)
        .having(func.count() >= MIN_READINGS_INSIDE)
        .subquery()
    )
    rows = await db.execute(
        select(
            per_session,
            AircastSession.title,
            AircastSession.start_time_local,
            AircastSession.sensor_package_name,
            AircastSession.run_id,
            Run.run_name,
        )
        .join(AircastSession, AircastSession.id == per_session.c.session_id)
        .outerjoin(Run, Run.id == AircastSession.run_id)
        .order_by(
            AircastSession.start_time_local.desc().nulls_last(),
            AircastSession.id.desc(),
        )
    )
    return list(rows.all())
