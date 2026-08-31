"""
Business logic for the runs module.
"""
from collections import defaultdict

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.modules.runs import repository
from app.modules.runs.schemas import (
    DeviceOut,
    ReadingOut,
    RunOut,
    RunReadingsOut,
    SessionReadingsOut,
)


async def list_runs(db: AsyncSession) -> list[RunOut]:
    runs = await repository.list_runs(db)
    return [RunOut.model_validate(run) for run in runs]


async def get_run_readings(
    db: AsyncSession,
    run_id: int,
    *,
    limit: int,
    offset: int,
) -> RunReadingsOut:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")

    sessions = await repository.list_sessions_for_run(db, run_id)
    session_ids = [session.id for session in sessions]
    readings_total = await repository.count_measurements_for_sessions(db, session_ids)
    measurements = await repository.list_measurements_for_sessions(
        db, session_ids, limit=limit, offset=offset
    )

    by_session: dict[int, list[ReadingOut]] = defaultdict(list)
    for measurement in measurements:
        by_session[measurement.session_id].append(ReadingOut.model_validate(measurement))

    session_payloads = [
        SessionReadingsOut(
            id=session.id,
            title=session.title,
            start_time_local=session.start_time_local,
            end_time_local=session.end_time_local,
            city=session.city,
            sensor_package_name=session.sensor_package_name,
            sensor_name=session.sensor_name,
            measurements_count=session.measurements_count,
            pm2_5_average_value=session.pm2_5_average_value,
            pm10_average_value=session.pm10_average_value,
            pm1_average_value=session.pm1_average_value,
            device=DeviceOut.model_validate(session.device) if session.device else None,
            readings=by_session.get(session.id, []),
        )
        for session in sessions
    ]

    return RunReadingsOut(
        run_id=run.id,
        sessions=session_payloads,
        readings_total=readings_total,
        limit=limit,
        offset=offset,
    )
