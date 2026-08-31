"""
Data-access for public run listing and AirCast readings.
"""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.aircast import AircastSession, AircastSessionMeasurement
from app.models.run import Run


async def list_runs(db: AsyncSession) -> list[Run]:
    result = await db.execute(
        select(Run).order_by(Run.date.desc().nulls_last(), Run.id.desc())
    )
    return list(result.scalars().all())


async def get_run(db: AsyncSession, run_id: int) -> Run | None:
    return await db.get(Run, run_id)


async def list_sessions_for_run(db: AsyncSession, run_id: int) -> list[AircastSession]:
    result = await db.execute(
        select(AircastSession)
        .where(AircastSession.run_id == run_id)
        .options(selectinload(AircastSession.device))
        .order_by(AircastSession.start_time_local.asc().nulls_last(), AircastSession.id.asc())
    )
    return list(result.scalars().all())


async def count_measurements_for_sessions(db: AsyncSession, session_ids: list[int]) -> int:
    if not session_ids:
        return 0
    result = await db.execute(
        select(func.count())
        .select_from(AircastSessionMeasurement)
        .where(AircastSessionMeasurement.session_id.in_(session_ids))
    )
    return int(result.scalar_one())


async def list_measurements_for_sessions(
    db: AsyncSession,
    session_ids: list[int],
    *,
    limit: int,
    offset: int,
) -> list[AircastSessionMeasurement]:
    if not session_ids:
        return []
    result = await db.execute(
        select(AircastSessionMeasurement)
        .where(AircastSessionMeasurement.session_id.in_(session_ids))
        .order_by(AircastSessionMeasurement.time.asc(), AircastSessionMeasurement.session_id.asc())
        .offset(offset)
        .limit(limit)
    )
    return list(result.scalars().all())
