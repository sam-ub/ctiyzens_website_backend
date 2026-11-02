"""
Find places by name, and summarise the AirBeam data inside one.

Lookup: the places table first, OpenStreetMap on a miss. A name that finds
several places returns them all, likeliest first, so the caller (the data
agent) can ask which one was meant. A name OSM doesn't know is not
remembered, so it is asked about again next time.

Data: only readings inside the place count, and each session counts once
(the mean of session means), so one sensor standing still for half an hour
doesn't outweigh ten people walking through.
"""
from __future__ import annotations

import datetime
import re
import unicodedata
from collections.abc import Sequence
from typing import Any

import httpx
from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, NotFoundError
from app.models.place import Place
from app.modules.aircast_sessions.repository import time_of_day_for_hour
from app.modules.aircast_sessions.schemas import TimeOfDay
from app.modules.places import nominatim, repository
from app.modules.places.schemas import (
    Evidence,
    PlaceDataOut,
    PlaceOut,
    PlaceSessionOut,
    PlaceSummaryOut,
    SessionSource,
    TimeOfDayStatsOut,
)

# Fewer sessions than this behind a figure and it is reported as thin.
STRONG_FROM_SESSIONS = 3


def normalize_search_name(text: str) -> str:
    """'  Bogotá ,  Usaquén ' -> 'bogota, usaquen'. The cache key for a search."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    collapsed = " ".join(plain.lower().split())
    return re.sub(r"\s*,\s*", ", ", collapsed).strip(" ,.")


async def find_places(
    db: AsyncSession,
    query: str,
    *,
    country_code: str | None = None,
    hub_id: int | None = None,
    client: httpx.AsyncClient | None = None,
) -> list[Place]:
    search_name = normalize_search_name(query)
    if not search_name:
        return []
    country = country_code.strip().lower() if country_code else None

    cached = await repository.find_by_search_name(db, search_name, country)
    if cached:
        return cached

    found = await nominatim.search(query.strip(), country_code=country, client=client)
    if not found:
        return []
    for place in found:
        await repository.upsert_osm_place(
            db, place, search_name=search_name, hub_id=hub_id
        )
    await db.commit()
    return await repository.find_by_search_name(db, search_name, country)


def evidence_for(sessions: int) -> Evidence:
    if sessions == 0:
        return Evidence.NONE
    return Evidence.THIN if sessions < STRONG_FROM_SESSIONS else Evidence.STRONG


def _mean(values: Sequence[float], digits: int) -> float | None:
    return round(sum(values) / len(values), digits) if values else None


def _stats(sessions: Sequence[PlaceSessionOut]) -> dict[str, Any]:
    means = [session.pm2_5_mean for session in sessions]
    return {
        "sessions": len(sessions),
        "readings": sum(session.readings_inside for session in sessions),
        "pm2_5_mean": _mean(means, 1),
        "pm2_5_lowest_session": min(means) if means else None,
        "pm2_5_highest_session": max(means) if means else None,
        "share_above_who": _mean([session.share_above_who for session in sessions], 2),
        "evidence": evidence_for(len(sessions)),
    }


def _session_out(row: Row[Any]) -> PlaceSessionOut:
    start = row.start_time_local
    return PlaceSessionOut(
        session_id=row.session_id,
        title=row.title,
        start_time_local=start,
        time_of_day=time_of_day_for_hour(start.hour) if start else None,
        sensor_package_name=row.sensor_package_name,
        run_id=row.run_id,
        run_name=row.run_name,
        readings_inside=int(row.readings_inside),
        pm2_5_mean=round(float(row.pm2_5_mean), 1),
        pm2_5_max=round(float(row.pm2_5_max), 1),
        share_above_who=round(float(row.share_above_who), 2),
    )


def summarise(sessions: Sequence[PlaceSessionOut]) -> tuple[PlaceSummaryOut, list[TimeOfDayStatsOut]]:
    dates = [session.start_time_local.date() for session in sessions if session.start_time_local]
    summary = PlaceSummaryOut(
        **_stats(sessions),
        runs=len({session.run_id for session in sessions if session.run_id is not None}),
        personal_sessions=sum(1 for session in sessions if session.run_id is None),
        first_date=min(dates) if dates else None,
        last_date=max(dates) if dates else None,
    )
    by_time_of_day = [
        TimeOfDayStatsOut(
            time_of_day=band,
            **_stats([session for session in sessions if session.time_of_day is band]),
        )
        for band in TimeOfDay
    ]
    return summary, by_time_of_day


async def place_data(
    db: AsyncSession,
    place_id: int,
    *,
    date_from: datetime.date | None = None,
    date_to: datetime.date | None = None,
    time_of_day: TimeOfDay | None = None,
    source: SessionSource = SessionSource.ALL,
    sessions_limit: int = 50,
) -> PlaceDataOut:
    if date_from and date_to and date_from > date_to:
        raise AppError("`from` must be on or before `to`.")
    place = await repository.get_place(db, place_id)
    if place is None:
        raise NotFoundError("Place not found.")

    rows = await repository.session_stats_in_place(
        db,
        place_id,
        date_from=date_from,
        date_to=date_to,
        time_of_day=time_of_day,
        source=source,
    )
    sessions = [_session_out(row) for row in rows]
    summary, by_time_of_day = summarise(sessions)
    return PlaceDataOut(
        place=PlaceOut.model_validate(place),
        date_from=date_from,
        date_to=date_to,
        time_of_day=time_of_day,
        source=source,
        who_pm2_5_guideline=repository.WHO_PM25_24H,
        summary=summary,
        by_time_of_day=by_time_of_day,
        sessions=sessions[:sessions_limit],
        total_sessions=len(sessions),
    )
