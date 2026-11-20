"""
Scoping: open, fixed sensors around a hub city, for choosing where to
activate next.

Results are kept in memory for a few hours per city: the networks update
hourly at best, and a city costs dozens of upstream requests. A build that
is already running is shared, and it keeps going if the visitor who started
it leaves, so a slow first load still fills the cache.
"""

from __future__ import annotations

import asyncio
import datetime
import logging
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ServiceUnavailableError
from app.models.aircast import AircastSession
from app.models.run import Run
from app.modules.runs import repository as runs_repository
from app.modules.scoping.cities import CITIES, City
from app.modules.scoping.providers import AirQo, OpenAQ, ProviderError, RawSensor
from app.modules.scoping.schemas import (
    HourOfDayOut,
    ScopingCityOut,
    ScopingCityRef,
    ScopingNetworkOut,
    ScopingRunOut,
    ScopingSensorOut,
)

logger = logging.getLogger(__name__)

CACHE_SECONDS = 6 * 60 * 60
PUBLISHED_RUN_STATUSES = ("publish", "published", "approved")
POINTS_PER_RUN = 120

_cache: dict[str, tuple[float, ScopingCityOut]] = {}
_building: dict[str, asyncio.Task] = {}
_hours_cache: dict[str, tuple[float, HourOfDayOut]] = {}


def city_or_404(key: str) -> City:
    city = CITIES.get(key.strip().lower())
    if city is None:
        raise NotFoundError("Scoping is not set up for that city.")
    return city


def list_cities() -> list[ScopingCityRef]:
    return [_city_ref(c) for c in sorted(CITIES.values(), key=lambda c: c.name)]


def _city_ref(city: City) -> ScopingCityRef:
    return ScopingCityRef(
        key=city.key, name=city.name, country=city.country, lat=city.lat, lon=city.lon, zoom=city.zoom
    )


def _sensor_out(sensor: RawSensor) -> ScopingSensorOut:
    return ScopingSensorOut(
        id=f"{sensor.network}:{sensor.external_id}",
        network=sensor.network,
        name=sensor.name,
        lat=sensor.lat,
        lon=sensor.lon,
        kind=sensor.kind,
        provider=sensor.provider,
        last_seen=sensor.last_seen or (max(sensor.days) if sensor.days else None),
        days=sorted(sensor.days.items()),
    )


async def _runs_in(db: AsyncSession, city: City) -> list[ScopingRunOut]:
    """Organised runs with sensor data inside the city's box, with sampled routes."""

    min_lon, min_lat, max_lon, max_lat = city.bbox
    rows = (
        await db.execute(
            select(AircastSession.id, Run.id, Run.run_name, Run.date, Run.public_slug)
            .join(Run, Run.id == AircastSession.run_id)
            .where(
                Run.cct_status.in_(PUBLISHED_RUN_STATUSES),
                AircastSession.latitude.between(min_lat, max_lat),
                AircastSession.longitude.between(min_lon, max_lon),
            )
            .order_by(Run.id, AircastSession.id)
        )
    ).all()
    first_session: dict[int, tuple[int, str | None, datetime.date | None, str]] = {}
    for session_id, run_id, name, date, slug in rows:
        first_session.setdefault(run_id, (session_id, name, date, slug))
    if not first_session:
        return []
    samples = await runs_repository.sample_measurements_per_session(
        db, [s[0] for s in first_session.values()], per_session=POINTS_PER_RUN
    )
    paths: dict[int, list[tuple[float, float]]] = {}
    for m in samples:
        if m.latitude is not None and m.longitude is not None:
            paths.setdefault(m.session_id, []).append((round(m.latitude, 5), round(m.longitude, 5)))
    return [
        ScopingRunOut(id=run_id, name=name, date=date, public_slug=slug, path=paths.get(session_id, []))
        for run_id, (session_id, name, date, slug) in first_session.items()
        if paths.get(session_id)
    ]


async def _build(city: City, runs: list[ScopingRunOut]) -> ScopingCityOut:
    openaq, airqo = OpenAQ(), AirQo()
    networks: list[ScopingNetworkOut] = []
    sensors: list[RawSensor] = []

    async def read_openaq():
        try:
            return await openaq.sensors(city), None
        except (ProviderError, Exception) as exc:  # noqa: BLE001 - one network must not sink the other
            logger.warning("OpenAQ failed for %s: %s", city.key, exc)
            return [], str(exc) if isinstance(exc, ProviderError) else "OpenAQ could not be reached."

    async def read_airqo():
        try:
            return await airqo.sensors(city)
        except (ProviderError, Exception) as exc:  # noqa: BLE001
            logger.warning("AirQo failed for %s: %s", city.key, exc)
            return [], str(exc) if isinstance(exc, ProviderError) else "AirQo could not be reached."

    (oa_sensors, oa_note), (aq_sensors, aq_note) = await asyncio.gather(read_openaq(), read_airqo())
    sensors.extend(aq_sensors)
    sensors.extend(oa_sensors)
    networks.append(ScopingNetworkOut(key="airqo", name="AirQo", sensors=len(aq_sensors), note=aq_note))
    networks.append(ScopingNetworkOut(key="openaq", name="OpenAQ", sensors=len(oa_sensors), note=oa_note))
    if not sensors and oa_note and aq_note:
        raise ServiceUnavailableError("The open sensor networks could not be read right now.")
    return ScopingCityOut(
        city=_city_ref(city),
        generated_at=datetime.datetime.now(datetime.UTC),
        networks=networks,
        sensors=[_sensor_out(s) for s in sensors],
        runs=runs,
    )


async def get_city(db: AsyncSession, key: str, *, refresh: bool = False) -> ScopingCityOut:
    city = city_or_404(key)
    cached = _cache.get(city.key)
    if cached and not refresh and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]

    task = _building.get(city.key)
    if task is None or task.done():
        runs = await _runs_in(db, city)  # uses the request's DB session, so read it here
        task = asyncio.create_task(_build(city, runs))
        _building[city.key] = task

        def _store(done: asyncio.Task, key: str = city.key) -> None:
            _building.pop(key, None)
            if not done.cancelled() and done.exception() is None:
                _cache[key] = (time.monotonic(), done.result())

        task.add_done_callback(_store)
    # shield: if this visitor gives up, the build still finishes for the next one.
    return await asyncio.shield(task)


async def warm(keys: list[str]) -> None:
    """Fill the cache for a few cities at start-up, so the first visitor does not wait."""

    from app.db.session import AsyncSessionLocal

    for key in keys:
        if not key.strip() or key.strip().lower() not in CITIES:
            continue
        try:
            async with AsyncSessionLocal() as db:
                await get_city(db, key)
        except Exception as exc:  # noqa: BLE001 - a failed warm-up only means a slower first visit
            logger.warning("Scoping warm-up failed for %s: %s", key, exc)


async def hour_of_day(sensor_id: str) -> HourOfDayOut:
    network, _, external = sensor_id.partition(":")
    if network != "openaq" or not external.isdigit():
        # AirQo's time-of-day profile needs its hourly history; not offered yet.
        return HourOfDayOut(sensor_id=sensor_id, hours=[None] * 24)
    cached = _hours_cache.get(sensor_id)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    try:
        hours = await OpenAQ().hour_of_day(external)
    except ProviderError as exc:
        raise ServiceUnavailableError(str(exc)) from exc
    result = HourOfDayOut(sensor_id=sensor_id, hours=hours)
    _hours_cache[sensor_id] = (time.monotonic(), result)
    return result
