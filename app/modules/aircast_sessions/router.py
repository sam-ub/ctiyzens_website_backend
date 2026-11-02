"""
AirCasting sessions router (the data portal's "All sensor data" tab).

Public endpoints (no auth), like the run readings they sit beside:
- GET /aircast-sessions
- GET /aircast-sessions/cities
- GET /aircast-sessions/{session_id}/readings
"""
import datetime

from fastapi import APIRouter, Query

from app.core.deps import DbSession
from app.modules.aircast_sessions import service
from app.modules.aircast_sessions.schemas import (
    AircastSessionReadingsOut,
    AircastSessionsOut,
    SessionCityOut,
    TimeOfDay,
)

router = APIRouter(prefix="/aircast-sessions", tags=["aircast-sessions"])


@router.get("", response_model=AircastSessionsOut)
async def list_sessions(
    db: DbSession,
    city: str = Query(min_length=1, description="Matched case-, accent- and separator-insensitively."),
    date_from: datetime.date = Query(alias="from", description="Inclusive local start date."),
    date_to: datetime.date = Query(alias="to", description="Inclusive local start date."),
    time_of_day: TimeOfDay | None = Query(default=None),
    limit: int = Query(default=500, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
):
    """Public sessions in a city and date range, newest first."""
    return await service.list_sessions(
        db,
        city=city,
        date_from=date_from,
        date_to=date_to,
        time_of_day=time_of_day,
        limit=limit,
        offset=offset,
    )


@router.get("/cities", response_model=list[SessionCityOut])
async def list_cities(db: DbSession):
    """Cities that have sessions, busiest first."""
    return await service.list_cities(db)


@router.get("/{session_id}/readings", response_model=AircastSessionReadingsOut)
async def get_session_readings(
    session_id: int,
    db: DbSession,
    limit: int = Query(default=2000, ge=1, le=10000),
    offset: int = Query(default=0, ge=0),
    per_session: int | None = Query(
        default=None,
        ge=1,
        le=5000,
        description="Return an evenly spaced sample of at most this many readings. Overrides limit/offset.",
    ),
):
    return await service.get_session_readings(
        db, session_id, limit=limit, offset=offset, per_session=per_session
    )
