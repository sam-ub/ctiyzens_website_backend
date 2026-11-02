"""
Data access for AirCasting sessions outside the run model (personal
recordings as well as run sessions).

Every session is served: UrbanBetter owns the AirBeam sensors, so all data
they collected is shown, whether or not it was contributed to AirCasting's
public map.
"""
import datetime
import re
import unicodedata

from sqlalchemy import extract, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.aircast import AircastSession
from app.modules.aircast_sessions.schemas import TimeOfDay

# Folded on both sides so "Bogotá", "bogota" and "addis_ababa" / "Addis Ababa" match.
_ACCENTED = "áàâäãåéèêëíìîïóòôöõúùûüñçý"
_PLAIN = "aaaaaaeeeeiiiiooooouuuuncy"
_SEPARATORS = r"[\s_-]+"

# Local start hours, [from, to).
_HOURS: dict[TimeOfDay, tuple[int, int]] = {
    TimeOfDay.MORNING: (6, 10),
    TimeOfDay.DAY: (10, 16),
    TimeOfDay.EVENING: (16, 20),
}


def city_key(value: str) -> str:
    """"Addis_Ababa", "Bogotá " → "addis ababa", "bogota"."""
    plain = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(_SEPARATORS, " ", plain.lower()).strip()


def _city_key_sql():
    lowered = func.translate(func.lower(AircastSession.city), _ACCENTED, _PLAIN)
    return func.trim(func.regexp_replace(lowered, _SEPARATORS, " ", "g"))


def time_of_day_for_hour(hour: int) -> TimeOfDay:
    for band, (low, high) in _HOURS.items():
        if low <= hour < high:
            return band
    return TimeOfDay.NIGHT


def start_time_conditions(
    date_from: datetime.date | None,
    date_to: datetime.date | None,
    time_of_day: TimeOfDay | None,
) -> list:
    """Inclusive local dates and an hour band, all on start_time_local."""
    conditions = []
    if date_from is not None:
        start = datetime.datetime.combine(date_from, datetime.time.min)
        conditions.append(AircastSession.start_time_local >= start)
    if date_to is not None:
        end = datetime.datetime.combine(date_to + datetime.timedelta(days=1), datetime.time.min)
        conditions.append(AircastSession.start_time_local < end)
    if time_of_day is not None:
        hour = extract("hour", AircastSession.start_time_local)
        if time_of_day is TimeOfDay.NIGHT:
            conditions.append(or_(hour >= 20, hour < 6))
        else:
            low, high = _HOURS[time_of_day]
            conditions.extend([hour >= low, hour < high])
    return conditions


def _filters(
    city: str,
    date_from: datetime.date,
    date_to: datetime.date,
    time_of_day: TimeOfDay | None,
):
    return [
        _city_key_sql() == city_key(city),
        *start_time_conditions(date_from, date_to, time_of_day),
    ]


async def list_sessions(
    db: AsyncSession,
    *,
    city: str,
    date_from: datetime.date,
    date_to: datetime.date,
    time_of_day: TimeOfDay | None,
    limit: int,
    offset: int,
) -> tuple[list[AircastSession], int]:
    conditions = _filters(city, date_from, date_to, time_of_day)
    total = await db.scalar(select(func.count()).select_from(AircastSession).where(*conditions))
    result = await db.execute(
        select(AircastSession)
        .where(*conditions)
        .order_by(AircastSession.start_time_local.desc().nulls_last(), AircastSession.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(result.scalars().all()), int(total or 0)


async def list_cities(db: AsyncSession) -> list[tuple[str, int]]:
    """Every city with sessions, as (normalised key, session count)."""
    key = _city_key_sql().label("key")
    result = await db.execute(
        select(key, func.count())
        .where(AircastSession.city.is_not(None))
        .group_by(key)
        .order_by(func.count().desc(), key)
    )
    return [(row[0], int(row[1])) for row in result.all() if row[0]]


async def get_session(db: AsyncSession, session_id: int) -> AircastSession | None:
    result = await db.execute(
        select(AircastSession)
        .where(AircastSession.id == session_id)
        .options(selectinload(AircastSession.device))
    )
    return result.scalar_one_or_none()
