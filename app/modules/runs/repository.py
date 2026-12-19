"""
Data-access for public run listing, AirCast readings, and Spotteron observations.
"""
import datetime

from sqlalchemy import Date, Integer, Numeric, cast, delete, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.models.aircast import (
    AircastDevice,
    AircastSession,
    AircastSessionMeasurement,
    DeviceCondition,
)
from app.models.heat import HeatReading
from app.models.hub import Hub
from app.models.project import Project
from app.models.run import Run, RunBooking, RunInvitation
from app.models.spotteron import SpotteronApi
from app.models.story import RunStoryPhoto
from app.models.user import User
from app.modules.runs.schemas import RunFilters
from app.modules.runs.timing import earliest_open_date, is_open_for_registration

PUBLISHED_STATUSES = ("publish", "published", "approved")
PENDING_STATUSES = ("pending", "draft", "changes")
EDITABLE_STATUSES = (*PENDING_STATUSES, "rejected")
# Spotteron stores this as "urbanbetter hub activity". Compare with spaces
# removed so "urban better hub activity" matches the same rows.
HUB_ACTIVITY_OBSERVATION_KEY = "urbanbetterhubactivity"


def _run_load_options():
    return (
        selectinload(Run.hub),
        selectinload(Run.sensor_assignments),
    )


async def list_runs(
    db: AsyncSession,
    filters: RunFilters,
    *,
    personal_user_id: int | None = None,
    staff_hub_id: int | None = None,
) -> list[Run]:
    query = (
        select(Run)
        .options(*_run_load_options())
        .where(Run.cct_status.in_(PUBLISHED_STATUSES))
    )
    if filters.upcoming:
        # A rough cut in the database; the exact "still taking registrations"
        # check needs each run's start time and time zone, so it runs below.
        query = query.where(Run.date.is_not(None), Run.date >= earliest_open_date())
    if filters.hub_id is not None:
        query = query.where(Run.hub_ref_id == filters.hub_id)
    if filters.country:
        query = query.where(func.lower(Run.country) == filters.country.casefold())
    if filters.project_id is not None:
        query = query.where(Run.project_id == filters.project_id)
    if filters.from_date is not None:
        query = query.where(Run.date >= filters.from_date)
    if filters.to_date is not None:
        query = query.where(Run.date <= filters.to_date)
    if filters.personal and personal_user_id is not None:
        attended = exists(
            select(RunBooking.id).where(
                RunBooking.run_id == Run.id,
                RunBooking.runner_id == personal_user_id,
            )
        )
        query = query.where(
            or_(attended, Run.hub_ref_id == staff_hub_id)
            if staff_hub_id is not None
            else attended
        )
    # The sign-up feed reads forwards from the runs still open; an archive reads backwards
    # from the most recent run, so the newest work is what a caller sees first.
    order = (
        (Run.date.asc(), Run.starting_time.asc().nulls_last(), Run.id)
        if filters.upcoming
        else (
            Run.date.desc().nulls_last(),
            Run.starting_time.desc().nulls_last(),
            Run.id.desc(),
        )
    )
    result = await db.execute(query.order_by(*order))
    runs = list(result.scalars().all())
    if filters.upcoming:
        runs = [run for run in runs if is_open_for_registration(run)]
    return runs


async def get_run(db: AsyncSession, run_id: int) -> Run | None:
    return await db.get(Run, run_id, options=_run_load_options())


async def get_published_run_by_slug(db: AsyncSession, slug: str) -> Run | None:
    result = await db.execute(
        select(Run)
        .where(
            Run.public_slug == slug,
            Run.cct_status.in_(PUBLISHED_STATUSES),
        )
        .options(*_run_load_options())
    )
    return result.scalar_one_or_none()


async def public_slug_exists(db: AsyncSession, slug: str) -> bool:
    return bool(await db.scalar(select(exists().where(Run.public_slug == slug))))


async def get_hub(db: AsyncSession, hub_id: int) -> Hub | None:
    return await db.get(Hub, hub_id)


async def get_project(db: AsyncSession, project_id: int) -> Project | None:
    return await db.get(Project, project_id)


async def list_organiser_runs(db: AsyncSession, organiser_id: int) -> list[Run]:
    result = await db.execute(
        select(Run)
        .options(*_run_load_options())
        .where(Run.organiser_id == organiser_id)
        .order_by(Run.date.desc().nulls_last(), Run.id.desc())
    )
    return list(result.scalars().all())


async def list_pending_runs(
    db: AsyncSession,
    *,
    hub_id: int | None = None,
) -> list[Run]:
    query = (
        select(Run)
        .options(*_run_load_options())
        .where(Run.cct_status.in_(PENDING_STATUSES))
    )
    if hub_id is not None:
        query = query.where(Run.hub_ref_id == hub_id)
    result = await db.execute(
        query.order_by(Run.date.asc().nulls_last(), Run.id.asc())
    )
    return list(result.scalars().all())


async def booking_metadata(
    db: AsyncSession,
    run_ids: list[int],
    *,
    runner_id: int | None = None,
) -> tuple[dict[int, int], set[int]]:
    """Return participant counts and the current user's booked run IDs."""
    if not run_ids:
        return {}, set()

    count_result = await db.execute(
        select(RunBooking.run_id, func.count(RunBooking.id))
        .where(RunBooking.run_id.in_(run_ids))
        .group_by(RunBooking.run_id)
    )
    counts = {
        int(run_id): int(count)
        for run_id, count in count_result.all()
        if run_id is not None
    }

    joined: set[int] = set()
    if runner_id is not None:
        joined_result = await db.execute(
            select(RunBooking.run_id).where(
                RunBooking.run_id.in_(run_ids),
                RunBooking.runner_id == runner_id,
            )
        )
        joined = {
            int(run_id)
            for run_id in joined_result.scalars().all()
            if run_id is not None
        }
    return counts, joined


async def list_bookings(db: AsyncSession, run_id: int) -> list[RunBooking]:
    result = await db.execute(
        select(RunBooking)
        .where(RunBooking.run_id == run_id)
        .order_by(
            RunBooking.runner_last_name.asc().nulls_last(),
            RunBooking.runner_first_name.asc().nulls_last(),
            RunBooking.id.asc(),
        )
    )
    return list(result.scalars().all())


async def find_booking(
    db: AsyncSession,
    run_id: int,
    runner_id: int,
) -> RunBooking | None:
    result = await db.execute(
        select(RunBooking).where(
            RunBooking.run_id == run_id,
            RunBooking.runner_id == runner_id,
        )
    )
    return result.scalar_one_or_none()


async def delete_booking(
    db: AsyncSession,
    run_id: int,
    runner_id: int,
) -> bool:
    booking = await find_booking(db, run_id, runner_id)
    if booking is None:
        return False
    await db.delete(booking)
    return True


async def delete_run(db: AsyncSession, run: Run) -> None:
    """Remove a run after detaching rows that must outlive it.

    Bookings go with the run. Sensor sessions and Spotteron observations
    keep their measurements, but lose the run link so the FK does not block
    the delete.
    """
    run_id = run.id
    await db.execute(delete(RunBooking).where(RunBooking.run_id == run_id))
    await db.execute(
        update(AircastSession)
        .where(AircastSession.run_id == run_id)
        .values(run_id=None)
    )
    await db.execute(
        update(SpotteronApi).where(SpotteronApi.run_id == run_id).values(run_id=None)
    )
    await db.delete(run)


async def get_users(db: AsyncSession, user_ids: list[int]) -> list[User]:
    result = await db.execute(select(User).where(User.id.in_(user_ids)))
    return list(result.scalars().all())


async def registered_emails(
    db: AsyncSession,
    normalized_emails: list[str],
) -> set[str]:
    result = await db.execute(
        select(func.lower(User.email)).where(func.lower(User.email).in_(normalized_emails))
    )
    return set(result.scalars().all())


async def existing_invitations(
    db: AsyncSession,
    run_id: int,
    normalized_emails: list[str],
) -> set[str]:
    result = await db.execute(
        select(RunInvitation.email_normalized).where(
            RunInvitation.run_id == run_id,
            RunInvitation.email_normalized.in_(normalized_emails),
        )
    )
    return set(result.scalars().all())


async def get_invitation(
    db: AsyncSession,
    token: str,
    *,
    for_update: bool = False,
) -> RunInvitation | None:
    query = (
        select(RunInvitation)
        .where(RunInvitation.token == token)
        .options(selectinload(RunInvitation.run))
    )
    if for_update:
        query = query.with_for_update()
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def list_sessions_for_run(db: AsyncSession, run_id: int) -> list[AircastSession]:
    result = await db.execute(
        select(AircastSession)
        .where(AircastSession.run_id == run_id)
        .options(selectinload(AircastSession.device))
        .order_by(AircastSession.start_time_local.asc().nulls_last(), AircastSession.id.asc())
    )
    return list(result.scalars().all())


async def list_assignable_sensors(
    db: AsyncSession,
    *,
    hub_id: int | None = None,
) -> list[AircastDevice]:
    query = (
        select(AircastDevice)
        .where(AircastDevice.device_condition == DeviceCondition.WORKING)
        .options(selectinload(AircastDevice.hub))
    )
    if hub_id is not None:
        query = query.where(AircastDevice.hub_id == hub_id)
    result = await db.execute(query.order_by(AircastDevice.sensor_package_name))
    return list(result.scalars().all())


async def get_working_sensors(
    db: AsyncSession,
    sensor_package_names: list[str],
) -> list[AircastDevice]:
    result = await db.execute(
        select(AircastDevice).where(
            AircastDevice.sensor_package_name.in_(sensor_package_names),
            AircastDevice.device_condition == DeviceCondition.WORKING,
        )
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


async def sample_measurements_per_session(
    db: AsyncSession,
    session_ids: list[int],
    *,
    per_session: int,
) -> list[AircastSessionMeasurement]:
    """
    At most `per_session` measurements from each session, evenly spaced.

    A run's sessions overlap in time, so a single time-ordered page across all
    of them (list_measurements_for_sessions) is spent on whichever sensors
    started first and later ones come back empty. Callers that need every
    sensor represented — a per-sensor chart or route — want this instead.
    """
    if not session_ids:
        return []

    measurement = AircastSessionMeasurement
    numbered = (
        select(
            measurement,
            func.row_number()
            .over(partition_by=measurement.session_id, order_by=measurement.time.asc())
            .label("sample_index"),
            func.count()
            .over(partition_by=measurement.session_id)
            .label("session_total"),
        )
        .where(measurement.session_id.in_(session_ids))
        .subquery()
    )
    sampled = aliased(measurement, numbered)

    # Keep every k-th row so the sample spans the session's full duration
    # rather than truncating it at the first `per_session` readings.
    step = cast(
        func.greatest(
            1, func.ceil(cast(numbered.c.session_total, Numeric) / per_session)
        ),
        Integer,
    )

    result = await db.execute(
        select(sampled)
        .where((numbered.c.sample_index - 1) % step == 0)
        .order_by(numbered.c.session_id, numbered.c.time)
    )
    return list(result.scalars().all())


def _hub_activity_on_date(run_date: datetime.date):
    type_key = func.lower(
        func.regexp_replace(
            func.coalesce(SpotteronApi.observation_type_on_the_move, ""),
            r"\s+",
            "",
            "g",
        )
    )
    return (
        SpotteronApi.spotted_at.is_not(None),
        cast(SpotteronApi.spotted_at, Date) == run_date,
        type_key == HUB_ACTIVITY_OBSERVATION_KEY,
    )


async def count_observations_for_run(db: AsyncSession, run_id: int) -> int:
    result = await db.execute(
        select(func.count()).select_from(SpotteronApi).where(SpotteronApi.run_id == run_id)
    )
    return int(result.scalar_one())


async def list_observations_for_run(
    db: AsyncSession,
    run_id: int,
    *,
    limit: int,
    offset: int,
) -> list[SpotteronApi]:
    result = await db.execute(
        select(SpotteronApi)
        .where(SpotteronApi.run_id == run_id)
        .order_by(SpotteronApi.spotted_at.asc().nulls_last(), SpotteronApi.root_id.asc())
        .offset(offset)
        .limit(limit)
    )
    return list(result.scalars().all())


async def count_hub_observations_on_date(
    db: AsyncSession, run_date: datetime.date | None
) -> int:
    if run_date is None:
        return 0
    result = await db.execute(
        select(func.count())
        .select_from(SpotteronApi)
        .where(*_hub_activity_on_date(run_date))
    )
    return int(result.scalar_one())


async def list_hub_observations_on_date(
    db: AsyncSession,
    run_date: datetime.date | None,
    *,
    limit: int,
    offset: int,
) -> list[SpotteronApi]:
    if run_date is None:
        return []
    result = await db.execute(
        select(SpotteronApi)
        .where(*_hub_activity_on_date(run_date))
        .order_by(SpotteronApi.spotted_at.asc().nulls_last(), SpotteronApi.root_id.asc())
        .offset(offset)
        .limit(limit)
    )
    return list(result.scalars().all())


async def get_run_for_brief(db: AsyncSession, run_id: int) -> Run | None:
    result = await db.execute(
        select(Run)
        .where(Run.id == run_id)
        .options(
            selectinload(Run.hub),
            selectinload(Run.project),
            selectinload(Run.organiser),
        )
    )
    return result.scalar_one_or_none()


async def measurement_stats_for_sessions(
    db: AsyncSession,
    session_ids: list[int],
) -> tuple[int, float | None, float | None, float | None]:
    if not session_ids:
        return 0, None, None, None
    result = await db.execute(
        select(
            func.count(AircastSessionMeasurement.pm2_5),
            func.avg(AircastSessionMeasurement.pm2_5),
            func.max(AircastSessionMeasurement.pm2_5),
            func.min(AircastSessionMeasurement.pm2_5),
        ).where(
            AircastSessionMeasurement.session_id.in_(session_ids),
            AircastSessionMeasurement.pm2_5.is_not(None),
        )
    )
    count, mean, maximum, minimum = result.one()
    return (
        int(count or 0),
        float(mean) if mean is not None else None,
        float(maximum) if maximum is not None else None,
        float(minimum) if minimum is not None else None,
    )


async def measurement_stats_by_session(
    db: AsyncSession,
    session_ids: list[int],
) -> dict[int, tuple[int, float | None, float | None, float | None]]:
    if not session_ids:
        return {}
    result = await db.execute(
        select(
            AircastSessionMeasurement.session_id,
            func.count(AircastSessionMeasurement.pm2_5),
            func.avg(AircastSessionMeasurement.pm2_5),
            func.max(AircastSessionMeasurement.pm2_5),
            func.min(AircastSessionMeasurement.pm2_5),
        )
        .where(
            AircastSessionMeasurement.session_id.in_(session_ids),
            AircastSessionMeasurement.pm2_5.is_not(None),
        )
        .group_by(AircastSessionMeasurement.session_id)
    )
    return {
        int(session_id): (
            int(count or 0),
            float(mean) if mean is not None else None,
            float(maximum) if maximum is not None else None,
            float(minimum) if minimum is not None else None,
        )
        for session_id, count, mean, maximum, minimum in result.all()
    }


async def peak_measurement_for_sessions(
    db: AsyncSession,
    session_ids: list[int],
) -> AircastSessionMeasurement | None:
    if not session_ids:
        return None
    result = await db.execute(
        select(AircastSessionMeasurement)
        .where(
            AircastSessionMeasurement.session_id.in_(session_ids),
            AircastSessionMeasurement.pm2_5.is_not(None),
        )
        .order_by(AircastSessionMeasurement.pm2_5.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def list_heat_for_run(db: AsyncSession, run_id: int) -> list[HeatReading]:
    result = await db.execute(
        select(HeatReading)
        .where(HeatReading.run_id == run_id)
        .order_by(HeatReading.recorded_at.asc(), HeatReading.id.asc())
    )
    return list(result.scalars().all())


async def replace_heat_for_sensor(
    db: AsyncSession,
    run_id: int,
    sensor_package_name: str,
    points: list[dict],
) -> list[HeatReading]:
    """Replace heat rows for one AirBeam. Other sensors on the run stay."""

    await db.execute(
        delete(HeatReading).where(
            HeatReading.run_id == run_id,
            HeatReading.sensor_package_name == sensor_package_name,
        )
    )
    rows = [
        HeatReading(
            run_id=run_id,
            sensor_package_name=sensor_package_name,
            latitude=point["latitude"],
            longitude=point["longitude"],
            temperature=point["temperature"],
            humidity=point["humidity"],
            recorded_at=point["recorded_at"],
        )
        for point in points
    ]
    db.add_all(rows)
    await db.commit()
    for row in rows:
        await db.refresh(row)
    return rows


# --- Story map -------------------------------------------------------------

#: A run needs at least this many located readings to count as having a GPS track.
MIN_TRACK_POINTS = 2


async def has_gps_track(db: AsyncSession, run_id: int) -> bool:
    """Whether any sensor on the run recorded located readings (not 0,0)."""

    located = (
        select(AircastSessionMeasurement.session_id)
        .join(AircastSession, AircastSession.id == AircastSessionMeasurement.session_id)
        .where(
            AircastSession.run_id == run_id,
            AircastSessionMeasurement.latitude.is_not(None),
            AircastSessionMeasurement.longitude.is_not(None),
            or_(
                AircastSessionMeasurement.latitude != 0,
                AircastSessionMeasurement.longitude != 0,
            ),
        )
        .limit(MIN_TRACK_POINTS)
        .subquery()
    )
    count = await db.scalar(select(func.count()).select_from(located))
    return int(count or 0) >= MIN_TRACK_POINTS


async def list_story_photos(db: AsyncSession, run_id: int) -> list[RunStoryPhoto]:
    result = await db.execute(
        select(RunStoryPhoto)
        .where(RunStoryPhoto.run_id == run_id)
        .order_by(RunStoryPhoto.created_at.asc(), RunStoryPhoto.id.asc())
    )
    return list(result.scalars().all())


async def get_story_photo(
    db: AsyncSession, run_id: int, photo_id: int
) -> RunStoryPhoto | None:
    photo = await db.get(RunStoryPhoto, photo_id)
    if photo is None or photo.run_id != run_id:
        return None
    return photo
