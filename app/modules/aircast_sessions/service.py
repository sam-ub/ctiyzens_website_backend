"""
Business logic for the data portal's "All sensor data" tab.
"""
import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, NotFoundError
from app.models.aircast import AircastSession
from app.modules.aircast_sessions import repository
from app.modules.aircast_sessions.schemas import (
    AircastSessionOut,
    AircastSessionReadingsOut,
    AircastSessionsOut,
    SessionCityOut,
    TimeOfDay,
)
from app.modules.runs.service import load_session_readings


def _located(lat: float | None, lon: float | None) -> bool:
    return lat is not None and lon is not None and (lat != 0 or lon != 0)


def session_out(session: AircastSession) -> AircastSessionOut:
    # Where the session started; the stored "latitude" is a fallback.
    lat, lon = session.start_latitude, session.start_longitude
    if not _located(lat, lon):
        lat, lon = session.latitude, session.longitude
    if not _located(lat, lon):
        lat = lon = None
    return AircastSessionOut(
        id=session.id,
        title=session.title,
        start_time_local=session.start_time_local,
        end_time_local=session.end_time_local,
        city=session.city,
        sensor_package_name=session.sensor_package_name,
        measurements_count=session.measurements_count,
        pm2_5_average_value=session.pm2_5_average_value,
        latitude=lat,
        longitude=lon,
        run_id=session.run_id,
    )


async def list_sessions(
    db: AsyncSession,
    *,
    city: str,
    date_from: datetime.date,
    date_to: datetime.date,
    time_of_day: TimeOfDay | None,
    limit: int,
    offset: int,
) -> AircastSessionsOut:
    if date_from > date_to:
        raise AppError("`from` must be on or before `to`.")
    sessions, total = await repository.list_sessions(
        db,
        city=city,
        date_from=date_from,
        date_to=date_to,
        time_of_day=time_of_day,
        limit=limit,
        offset=offset,
    )
    return AircastSessionsOut(
        sessions=[session_out(session) for session in sessions],
        total=total,
        limit=limit,
        offset=offset,
    )


async def list_cities(db: AsyncSession) -> list[SessionCityOut]:
    return [
        SessionCityOut(key=key, label=key.title(), sessions=count)
        for key, count in await repository.list_cities(db)
    ]


async def get_session_readings(
    db: AsyncSession,
    session_id: int,
    *,
    limit: int,
    offset: int,
    per_session: int | None = None,
) -> AircastSessionReadingsOut:
    session = await repository.get_session(db, session_id)
    if session is None:
        raise NotFoundError("Session not found.")

    payloads, readings_total, readings_returned = await load_session_readings(
        db, [session], limit=limit, offset=offset, per_session=per_session
    )
    return AircastSessionReadingsOut(
        session_id=session.id,
        run_id=session.run_id,
        sessions=payloads,
        readings_total=readings_total,
        readings_returned=readings_returned,
        limit=limit,
        offset=offset,
        per_session=per_session,
    )
