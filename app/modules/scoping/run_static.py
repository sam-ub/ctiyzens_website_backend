"""
Fixed sensors near an organised run: the OpenAQ and AirQo sensors within a few
km of the run's route, with their hourly PM2.5 around the time it was on, for
the run's cards and chart in the data portal.

Run readings are stored in local clock time without an offset, while both
networks answer in UTC, so the area's UTC offset is needed to line them up. It
is read from OpenAQ's own local timestamps, with a per-country fallback (none
of these countries changes its clocks).
"""

from __future__ import annotations

import asyncio
import datetime
import logging
import math
import time

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.aircast import AircastSessionMeasurement
from app.modules.runs import repository as runs_repository
from app.modules.scoping.providers import AirQo, OpenAQ, ProviderError, RawSensor
from app.modules.scoping.schemas import RunStaticOut, RunStaticSensorOut

logger = logging.getLogger(__name__)

RADIUS_KM = 5.0
#: OpenAQ's largest search radius.
MAX_SEARCH_M = 25_000
ROUTE_POINTS_PER_SESSION = 200
CACHE_SECONDS = 6 * 60 * 60
HOUR = datetime.timedelta(hours=1)

#: Fallback UTC offsets (hours) when OpenAQ has no local timestamp to read.
COUNTRY_UTC_OFFSET = {
    "nigeria": 1, "cameroon": 1, "ghana": 0, "senegal": 0, "kenya": 3, "uganda": 3,
    "tanzania": 3, "ethiopia": 3, "rwanda": 2, "zambia": 2, "malawi": 2, "mozambique": 2,
    "south africa": 2, "zimbabwe": 2, "united kingdom": 0,
}

_cache: dict[int, tuple[float, RunStaticOut]] = {}


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def _distance_to_route(sensor: RawSensor, route: list[tuple[float, float]]) -> float:
    return min(_km((sensor.lat, sensor.lon), point) for point in route)


def _local_label(utc_hour: datetime.datetime, offset: datetime.timedelta) -> str:
    """An hourly reading is plotted at the middle of its hour, in local time."""
    return (utc_hour + offset + HOUR / 2).isoformat(timespec="seconds")


def _overlaps(utc_hour: datetime.datetime, start: datetime.datetime, end: datetime.datetime) -> bool:
    return utc_hour < end and utc_hour + HOUR > start


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _empty(run_id: int, note: str) -> RunStaticOut:
    return RunStaticOut(
        run_id=run_id, radius_km=RADIUS_KM, window_start=None, window_end=None, utc_offset_minutes=None,
        avg_during_run=None, hourly=[], sensors=[], notes=[note],
    )


async def _route_and_window(db: AsyncSession, session_ids: list[int]):
    m = AircastSessionMeasurement
    first, last = (
        await db.execute(select(func.min(m.time), func.max(m.time)).where(m.session_id.in_(session_ids)))
    ).one()
    samples = await runs_repository.sample_measurements_per_session(
        db, session_ids, per_session=ROUTE_POINTS_PER_SESSION
    )
    route = [
        (float(s.latitude), float(s.longitude))
        for s in samples
        if s.latitude is not None and s.longitude is not None and (s.latitude, s.longitude) != (0, 0)
    ]
    return route, first, last


async def get_run_static(db: AsyncSession, run_id: int) -> RunStaticOut:
    cached = _cache.get(run_id)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]

    run = await runs_repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    sessions = await runs_repository.list_sessions_for_run(db, run_id)
    if not sessions:
        return _empty(run_id, "This run has no sensor sessions yet.")
    route, first, last = await _route_and_window(db, [s.id for s in sessions])
    if not route or first is None or last is None:
        return _empty(run_id, "This run has no GPS track, so there is no route to search around.")

    result = await _build(run_id, route, first, last, (run.country or "").strip().lower())
    _cache[run_id] = (time.monotonic(), result)
    return result


async def _build(
    run_id: int,
    route: list[tuple[float, float]],
    first_local: datetime.datetime,
    last_local: datetime.datetime,
    country: str,
) -> RunStaticOut:
    notes: list[str] = []
    centre = (sum(p[0] for p in route) / len(route), sum(p[1] for p in route) / len(route))
    reach_km = max(_km(centre, p) for p in route) + RADIUS_KM
    if reach_km * 1000 > MAX_SEARCH_M:
        notes.append("The route is long: only sensors within 25 km of its middle were searched.")
    search_m = int(min(MAX_SEARCH_M, reach_km * 1000))

    openaq, airqo = OpenAQ(), AirQo()
    oa_sensors: list[RawSensor] = []
    offset: datetime.timedelta | None = None
    try:
        oa_sensors, offset = await openaq.near(centre[0], centre[1], search_m)
    except ProviderError as exc:
        notes.append(str(exc))
    except Exception:  # noqa: BLE001 - one network must not sink the other
        logger.exception("OpenAQ lookup failed for run %s", run_id)
        notes.append("OpenAQ could not be reached.")

    if offset is None and country in COUNTRY_UTC_OFFSET:
        offset = datetime.timedelta(hours=COUNTRY_UTC_OFFSET[country])
    if offset is None:
        offset = datetime.timedelta(0)
        notes.append("The area's time zone isn't known, so readings are lined up as if it were UTC.")

    start_utc = first_local - offset
    end_utc = last_local - offset
    # A whole hour either side, so the first and last hours are complete.
    fetch_from = start_utc.replace(minute=0, second=0, microsecond=0) - HOUR
    fetch_to = end_utc.replace(minute=0, second=0, microsecond=0) + 2 * HOUR

    near_oa = [(s, _distance_to_route(s, route)) for s in oa_sensors]
    near_oa = [(s, d) for s, d in near_oa if d <= RADIUS_KM]

    async def oa_hours(sensor: RawSensor) -> dict[datetime.datetime, float]:
        try:
            return await openaq.hourly(sensor.external_id, fetch_from, fetch_to)
        except ProviderError as exc:
            logger.warning("OpenAQ hours failed for sensor %s: %s", sensor.external_id, exc)
            return {}

    async def read_airqo():
        try:
            return await airqo.hourly(centre[0], centre[1], search_m / 1000, fetch_from, fetch_to)
        except ProviderError as exc:
            return [], {}, str(exc)
        except Exception:  # noqa: BLE001
            logger.exception("AirQo lookup failed for run %s", run_id)
            return [], {}, "AirQo could not be reached."

    # OpenAQ republishes AirQo's sensors; read those from AirQo itself so a
    # device isn't counted twice. If AirQo can't be read, OpenAQ's copy stays.
    aq_sites, aq_hours, aq_note = await read_airqo()
    if aq_note:
        notes.append(aq_note)
    if aq_sites:
        near_oa = [(s, d) for s, d in near_oa if "airqo" not in f"{s.provider} {s.name}".lower()]
    oa_hourly = await asyncio.gather(*(oa_hours(s) for s, _ in near_oa))

    readings: list[tuple[RawSensor, float, dict[datetime.datetime, float]]] = [
        (s, d, hours) for (s, d), hours in zip(near_oa, oa_hourly, strict=True)
    ]
    for site in aq_sites:
        distance = _distance_to_route(site, route)
        if distance <= RADIUS_KM:
            readings.append((site, distance, aq_hours.get(site.external_id, {})))

    sensors: list[RunStaticSensorOut] = []
    by_hour: dict[datetime.datetime, list[float]] = {}
    for sensor, distance, hours in readings:
        if not hours:
            continue  # nothing around the run: leave it out rather than show an empty sensor
        for when, value in hours.items():
            by_hour.setdefault(when, []).append(value)
        sensors.append(
            RunStaticSensorOut(
                id=f"{sensor.network}:{sensor.external_id}",
                network=sensor.network,
                name=sensor.name,
                kind=sensor.kind,
                provider=sensor.provider,
                lat=sensor.lat,
                lon=sensor.lon,
                distance_km=round(distance, 2),
                avg=_mean([v for w, v in hours.items() if _overlaps(w, start_utc, end_utc)]),
                hours=[(_local_label(w, offset), v) for w, v in sorted(hours.items())],
            )
        )
    sensors.sort(key=lambda s: s.distance_km)

    hourly = [(_local_label(w, offset), _mean(v) or 0.0, len(v)) for w, v in sorted(by_hour.items())]
    during = [_mean(v) for w, v in by_hour.items() if _overlaps(w, start_utc, end_utc)]
    avg_during_run = _mean([v for v in during if v is not None])
    if not sensors:
        notes.append(f"No open sensor within {RADIUS_KM:g} km of the route reported during the run.")

    return RunStaticOut(
        run_id=run_id,
        radius_km=RADIUS_KM,
        window_start=first_local.isoformat(timespec="seconds"),
        window_end=last_local.isoformat(timespec="seconds"),
        utc_offset_minutes=int(offset.total_seconds() // 60),
        avg_during_run=avg_during_run,
        hourly=hourly,
        sensors=sensors,
        notes=notes,
    )
