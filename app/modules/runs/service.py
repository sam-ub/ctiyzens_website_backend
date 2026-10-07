"""
Business logic for the runs module.
"""

import datetime
import json
import logging
import math
import secrets
from collections import Counter, defaultdict
from itertools import pairwise

import httpx
from fastapi import BackgroundTasks
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import (
    AppError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
    UnauthorizedError,
)
from app.models.run import Run, RunBooking, RunInvitation, RunSensorAssignment
from app.models.user import Role, User
from app.modules.media import s3
from app.modules.notifications import service as notification_service
from app.modules.runs import brief_facts, brief_llm, brief_pptx, repository
from app.modules.runs.heat import summarise_heat
from app.modules.runs.schemas import (
    AirQualityFacts,
    AircastSyncOut,
    AircastSyncRequest,
    AssignableSensorOut,
    BookingOut,
    BriefDraftOut,
    BriefFactsOut,
    BriefNarrative,
    DeviceOut,
    HeatPointOut,
    HeatReadingsOut,
    HeatUploadRequest,
    InvitationAcceptRequest,
    InvitationCreated,
    InvitationDetails,
    InvitationsRequest,
    JoinRunOut,
    JoinRunRequest,
    ObservationFacts,
    ObservationOut,
    ParticipantsRequest,
    PeakReading,
    ReadingOut,
    RunCreate,
    RunDecisionOut,
    RunFilters,
    RunObservationsOut,
    RunOut,
    RunReadingsOut,
    RunUpdate,
    SensorFacts,
    SensorReadingPoint,
    SessionReadingsOut,
    TagCount,
)
from app.modules.runs.slugs import slug_base
from app.tasks.email import send_run_invitation_email, send_run_joined_email
from app.tasks.aircast import sync_aircast_devices
from app.tasks.spotteron import publish_run_to_spotteron

logger = logging.getLogger(__name__)

PUBLISHED_STATUS = "published"
REJECTED_STATUS = "rejected"
INVITATION_LIFETIME = datetime.timedelta(days=14)
RUN_CREATOR_ROLES = {
    Role.RUN_LEADER,
    Role.HUB_COORDINATOR,
    Role.HUB_SUPERVISOR,
    Role.ADMIN,
}
RUN_APPROVER_ROLES = {
    Role.HUB_COORDINATOR,
    Role.HUB_SUPERVISOR,
    Role.ADMIN,
}
RUN_STAFF_ROLES = RUN_APPROVER_ROLES
RUN_DELETER_ROLES = {Role.ADMIN, Role.HUB_SUPERVISOR}


def _run_out(
    run: Run,
    *,
    participant_count: int = 0,
    is_joined: bool = False,
    expose_whatsapp: bool = False,
) -> RunOut:
    hub = run.__dict__.get("hub")
    assignments = run.__dict__.get("sensor_assignments", [])
    return RunOut.model_validate(run).model_copy(
        update={
            "run_image": s3.public_run_image_url(run.run_image),
            "hub_name": hub.hub_name if hub is not None else None,
            "participant_count": participant_count,
            "is_joined": is_joined,
            "whatsapp_group_chat_link": (
                run.whatsapp_group_chat_link if expose_whatsapp else None
            ),
            "sensor_package_names": [
                assignment.sensor_package_name for assignment in assignments
            ],
        }
    )


async def _runs_out(
    db: AsyncSession,
    runs: list[Run],
    *,
    user_id: int | None = None,
    expose_private: bool = False,
) -> list[RunOut]:
    counts, joined = await repository.booking_metadata(
        db,
        [run.id for run in runs],
        runner_id=user_id,
    )
    return [
        _run_out(
            run,
            participant_count=counts.get(run.id, 0),
            is_joined=run.id in joined,
            expose_whatsapp=expose_private or run.id in joined,
        )
        for run in runs
    ]


def _route_coordinates(route: dict) -> list[list[float]]:
    geometry = route["geometry"] if route["type"] == "Feature" else route
    return geometry["coordinates"]


def route_distance_km(route: dict) -> float:
    coordinates = _route_coordinates(route)
    distance = 0.0
    for start, end in pairwise(coordinates):
        lon1, lat1 = map(math.radians, start[:2])
        lon2, lat2 = map(math.radians, end[:2])
        delta_lat = lat2 - lat1
        delta_lon = lon2 - lon1
        a = (
            math.sin(delta_lat / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
        )
        distance += 2 * 6371.0088 * math.asin(math.sqrt(a))
    return round(distance, 3)


async def _unique_public_slug(db: AsyncSession, name: str) -> str:
    base = slug_base(name)
    candidate = base
    suffix = 2
    while await repository.public_slug_exists(db, candidate):
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate


async def _validated_sensors(
    db: AsyncSession,
    sensor_package_names: list[str],
):
    sensors = await repository.get_working_sensors(db, sensor_package_names)
    found = {sensor.sensor_package_name for sensor in sensors}
    missing = [name for name in sensor_package_names if name not in found]
    if missing:
        raise ConflictError(
            "These sensors are unavailable or not working: " + ", ".join(missing)
        )
    return sensors


def _ensure_hub_scoped(user: User, hub_id: int) -> None:
    if user.hub_id is None or user.hub_id != hub_id:
        raise PermissionDeniedError("You may only manage runs in your own hub.")


def _can_manage_run(user: User, run: Run) -> bool:
    if run.organiser_id == user.id:
        return True
    if user.role in {Role.ADMIN, Role.HUB_SUPERVISOR}:
        return True
    if user.role == Role.HUB_COORDINATOR:
        return user.hub_id is not None and run.hub_ref_id == user.hub_id
    return False


def _can_staff_run(user: User, run: Run) -> bool:
    if user.role in {Role.ADMIN, Role.HUB_SUPERVISOR}:
        return True
    return (
        user.role == Role.HUB_COORDINATOR
        and user.hub_id is not None
        and run.hub_ref_id == user.hub_id
    )


def _can_delete_run(user: User) -> bool:
    return user.role in RUN_DELETER_ROLES


def _is_upcoming_published(run: Run) -> bool:
    return (
        run.cct_status in repository.PUBLISHED_STATUSES
        and run.date is not None
        and run.date >= datetime.datetime.now(datetime.UTC).date()
    )


def _whatsapp_group_link(run: Run) -> str:
    if not run.whatsapp_group_chat_link:
        raise ConflictError(
            "This run does not have a WhatsApp group yet. Ask the organiser to add one."
        )
    return run.whatsapp_group_chat_link


async def _validated_hub_and_project(
    db: AsyncSession,
    hub_id: int,
    project_id: int | None,
):
    hub = await repository.get_hub(db, hub_id)
    if hub is None:
        raise NotFoundError("Hub not found.")
    if project_id is not None and await repository.get_project(db, project_id) is None:
        raise NotFoundError("Project not found.")
    return hub


async def list_runs(
    db: AsyncSession,
    filters: RunFilters,
    user: User | None = None,
) -> list[RunOut]:
    if filters.personal and user is None:
        raise UnauthorizedError("Sign in to view your past runs.")
    staff_hub_id = (
        user.hub_id if user is not None and user.role in RUN_STAFF_ROLES else None
    )
    runs = await repository.list_runs(
        db,
        filters,
        personal_user_id=user.id if user is not None else None,
        staff_hub_id=staff_hub_id,
    )
    return await _runs_out(db, runs, user_id=user.id if user else None)


async def list_my_runs(db: AsyncSession, user: User) -> list[RunOut]:
    runs = await repository.list_organiser_runs(db, user.id)
    return await _runs_out(db, runs, user_id=user.id, expose_private=True)


async def list_pending_runs(db: AsyncSession, user: User) -> list[RunOut]:
    if user.role in {Role.ADMIN, Role.HUB_SUPERVISOR}:
        runs = await repository.list_pending_runs(db)
    elif user.role == Role.HUB_COORDINATOR:
        if user.hub_id is None:
            return []
        runs = await repository.list_pending_runs(db, hub_id=user.hub_id)
    elif user.role == Role.RUN_LEADER:
        runs = [
            run
            for run in await repository.list_organiser_runs(db, user.id)
            if run.cct_status in repository.PENDING_STATUSES
        ]
    else:
        raise PermissionDeniedError()
    return await _runs_out(db, runs, user_id=user.id, expose_private=True)


async def get_run_by_slug(
    db: AsyncSession,
    slug: str,
    user: User | None,
) -> RunOut:
    run = await repository.get_published_run_by_slug(db, slug)
    if run is None or not _is_upcoming_published(run):
        raise NotFoundError("Run not found.")
    counts, joined = await repository.booking_metadata(
        db,
        [run.id],
        runner_id=user.id if user else None,
    )
    is_joined = run.id in joined
    return _run_out(
        run,
        participant_count=counts.get(run.id, 0),
        is_joined=is_joined,
        expose_whatsapp=is_joined,
    )


async def pull_aircast_data(
    db: AsyncSession,
    run_id: int,
    data: AircastSyncRequest,
    background_tasks: BackgroundTasks,
) -> AircastSyncOut:
    if not settings.AIRCAST_SYNC_TOKEN.strip() or not settings.AIRCAST_SYNC_URL.strip():
        raise ServiceUnavailableError("AirCast sync is not configured.")

    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    if run.date is None:
        raise AppError("This run has no date to sync.")

    names = data.sensor_package_names
    sensors = await repository.get_working_sensors(db, names)
    found = {sensor.sensor_package_name for sensor in sensors}
    missing = [name for name in names if name not in found]
    if missing:
        raise NotFoundError(f"Sensors not found: {', '.join(missing)}.")

    background_tasks.add_task(
        sync_aircast_devices,
        run.id,
        run.date.isoformat(),
        names,
    )
    return AircastSyncOut(devices=len(names))


async def list_assignable_sensors(
    db: AsyncSession,
    user: User,
    *,
    hub_id: int | None,
) -> list[AssignableSensorOut]:
    if user.role not in RUN_CREATOR_ROLES:
        raise PermissionDeniedError("Your role cannot assign sensors to runs.")
    sensors = await repository.list_assignable_sensors(db, hub_id=hub_id)
    return [
        AssignableSensorOut(
            sensor_package_name=sensor.sensor_package_name,
            hub_id=sensor.hub_id,
            hub_name=sensor.hub.hub_name if sensor.hub else None,
            city=sensor.city,
        )
        for sensor in sensors
    ]


def _queue_spotteron_publish(
    background_tasks: BackgroundTasks | None,
    run: Run,
) -> None:
    if background_tasks is None:
        return
    if run.cct_status != PUBLISHED_STATUS:
        return
    if run.spotteron_activity_id is not None:
        return
    background_tasks.add_task(publish_run_to_spotteron, run.id)


async def create_run(
    db: AsyncSession,
    data: RunCreate,
    user: User,
    background_tasks: BackgroundTasks | None = None,
) -> RunOut:
    if user.role not in RUN_CREATOR_ROLES:
        raise PermissionDeniedError("Your role cannot create runs.")
    if data.date < datetime.datetime.now(datetime.UTC).date():
        raise ConflictError("A new run must be scheduled for today or later.")
    if user.role in {Role.RUN_LEADER, Role.HUB_COORDINATOR}:
        _ensure_hub_scoped(user, data.hub_ref_id)

    hub = await _validated_hub_and_project(db, data.hub_ref_id, data.project_id)
    await _validated_sensors(db, data.sensor_package_names)
    coordinates = _route_coordinates(data.route)
    last_lon, last_lat = coordinates[-1][:2]
    run = Run(
        run_name=data.run_name,
        public_slug=await _unique_public_slug(db, data.run_name),
        run_description=data.description,
        run_distance=route_distance_km(data.route),
        run_image=str(data.image_url) if data.image_url else None,
        date=data.date,
        starting_time=data.start_time,
        starting_location=data.meeting_address or data.starting_address,
        starting_address=data.starting_address,
        end_address=f"{last_lat:.6f}, {last_lon:.6f}",
        route=json.dumps(data.route, separators=(",", ":")),
        city=hub.hub_city,
        country=data.country,
        hub_id=str(hub.id),
        hub_ref_id=hub.id,
        project_id=data.project_id,
        organiser_email_address=user.email,
        organiser_id=user.id,
        whatsapp_group_chat_link=str(data.whatsapp_link),
        cct_status=("pending" if user.role == Role.RUN_LEADER else PUBLISHED_STATUS),
        cct_created=datetime.datetime.now(datetime.UTC).replace(tzinfo=None),
    )
    run.hub = hub
    run.sensor_assignments = [
        RunSensorAssignment(sensor_package_name=name)
        for name in data.sensor_package_names
    ]
    db.add(run)
    try:
        await db.flush()
        db.add(
            RunBooking(
                run_name=run.run_name,
                run_post_id=run.id,
                runner_user_id=user.id,
                runner_first_name=user.first_name,
                runner_last_name=user.last_name,
                email_address=user.email.casefold(),
                whatsapp_number=user.whatsapp_number,
                run_leader_user_id=user.id,
                run_leader_email_address=user.email,
                run_id=run.id,
                runner_id=user.id,
            )
        )
        await db.commit()
        await db.refresh(run)
        await db.refresh(run, attribute_names=["hub"])
    except Exception:
        await db.rollback()
        raise
    _queue_spotteron_publish(background_tasks, run)
    if run.cct_status == "pending":
        coordinators = await notification_service.users_with_roles(
            db,
            {Role.HUB_COORDINATOR},
            hub_id=run.hub_ref_id,
        )
        network_reviewers = await notification_service.users_with_roles(
            db,
            {Role.HUB_SUPERVISOR, Role.ADMIN},
        )
        await notification_service.deliver(
            db,
            [*coordinators, *network_reviewers],
            notification_type="run_submitted",
            title=f"Run awaiting approval: {run.run_name or 'Untitled run'}",
            body=(
                f"{user.first_name} {user.last_name} submitted a run for "
                f"{run.hub.hub_name if run.hub else 'their hub'}."
            ),
            href="/dashboard/approvals",
            background_tasks=background_tasks,
            exclude_user_id=user.id,
            email_users=coordinators,
            extra_email_addresses=settings.supervisor_to_receive_email_list,
        )
    return _run_out(
        run,
        participant_count=1,
        is_joined=True,
        expose_whatsapp=True,
    )


async def update_run(
    db: AsyncSession,
    run_id: int,
    data: RunUpdate,
    user: User,
) -> RunOut:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    if not _can_manage_run(user, run):
        raise PermissionDeniedError()

    changes = data.model_dump(exclude_unset=True)
    target_hub_id = changes.get("hub_ref_id", run.hub_ref_id)
    if target_hub_id is None:
        raise ConflictError("A run must belong to a hub.")
    if user.role in {Role.RUN_LEADER, Role.HUB_COORDINATOR}:
        _ensure_hub_scoped(user, target_hub_id)
    target_project_id = changes.get("project_id", run.project_id)
    hub = await _validated_hub_and_project(db, target_hub_id, target_project_id)
    if "sensor_package_names" in changes:
        await _validated_sensors(db, changes["sensor_package_names"])

    if (
        "date" in changes
        and changes["date"] < datetime.datetime.now(datetime.UTC).date()
    ):
        raise ConflictError("A run must be scheduled for today or later.")
    mapping = {
        "description": "run_description",
        "image_url": "run_image",
        "start_time": "starting_time",
        "meeting_address": "starting_location",
        "whatsapp_link": "whatsapp_group_chat_link",
    }
    for field, value in changes.items():
        if field == "sensor_package_names":
            run.sensor_assignments = [
                RunSensorAssignment(sensor_package_name=name)
                for name in value
            ]
            continue
        if field == "route":
            run.route = json.dumps(value, separators=(",", ":"))
            run.run_distance = route_distance_km(value)
            last_lon, last_lat = _route_coordinates(value)[-1][:2]
            run.end_address = f"{last_lat:.6f}, {last_lon:.6f}"
        elif field in {"image_url", "whatsapp_link"}:
            setattr(run, mapping[field], str(value) if value else None)
        else:
            setattr(run, mapping.get(field, field), value)
    run.hub_id = str(target_hub_id)
    run.hub = hub
    run.city = hub.hub_city
    run.cct_modified = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    try:
        await db.commit()
        await db.refresh(run)
        await db.refresh(run, attribute_names=["hub"])
    except Exception:
        await db.rollback()
        raise
    counts, joined = await repository.booking_metadata(db, [run.id], runner_id=user.id)
    return _run_out(
        run,
        participant_count=counts.get(run.id, 0),
        is_joined=run.id in joined,
        expose_whatsapp=True,
    )


async def delete_run(db: AsyncSession, run_id: int, user: User) -> None:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    if not _can_delete_run(user):
        raise PermissionDeniedError("Only an admin or hub supervisor can delete a run.")
    try:
        await repository.delete_run(db, run)
        await db.commit()
    except Exception:
        await db.rollback()
        raise


async def decide_run(
    db: AsyncSession,
    run_id: int,
    user: User,
    *,
    approve: bool,
    background_tasks: BackgroundTasks | None = None,
) -> RunDecisionOut:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    if user.role not in RUN_APPROVER_ROLES or not _can_staff_run(user, run):
        raise PermissionDeniedError()
    if run.cct_status not in repository.EDITABLE_STATUSES:
        raise ConflictError("This run has already been decided.")
    if approve:
        _whatsapp_group_link(run)
        if not run.sensor_assignments:
            raise ConflictError("Assign at least one working sensor before approval.")
        await _validated_sensors(
            db,
            [assignment.sensor_package_name for assignment in run.sensor_assignments],
        )
    run.cct_status = PUBLISHED_STATUS if approve else REJECTED_STATUS
    run.cct_modified = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    await db.commit()
    if approve:
        _queue_spotteron_publish(background_tasks, run)
    organiser = await db.get(User, run.organiser_id) if run.organiser_id else None
    if organiser is not None:
        decision = "approved" if approve else "rejected"
        await notification_service.deliver(
            db,
            [organiser],
            notification_type=f"run_{decision}",
            title=f"Your run was {decision}",
            body=f"{run.run_name or 'Your run'} was {decision}.",
            href="/dashboard/runs",
            background_tasks=background_tasks,
            exclude_user_id=user.id,
        )
    return RunDecisionOut(id=run.id, status=run.cct_status)


async def _notify_organiser_of_join(
    db: AsyncSession,
    run: Run,
    runner: User,
    background_tasks: BackgroundTasks | None,
) -> None:
    if run.organiser_id is None:
        return
    organisers = await repository.get_users(db, [run.organiser_id])
    run_name = run.run_name or "your run"
    await notification_service.deliver(
        db,
        organisers,
        notification_type="run_joined",
        title=f"New runner joined {run_name}",
        body=f"{runner.first_name} {runner.last_name} joined {run_name}.",
        href="/dashboard/runs",
        background_tasks=background_tasks,
        exclude_user_id=runner.id,
    )


async def join_run(
    db: AsyncSession,
    run_id: int,
    data: JoinRunRequest,
    user: User,
    background_tasks: BackgroundTasks | None = None,
) -> JoinRunOut:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    if not _is_upcoming_published(run):
        raise ConflictError("Only published upcoming runs can be joined.")
    whatsapp_group_link = _whatsapp_group_link(run)
    if await repository.find_booking(db, run_id, user.id):
        raise ConflictError("You have already joined this run.")
    booking = RunBooking(
        run_name=run.run_name,
        run_post_id=run.id,
        runner_user_id=user.id,
        runner_first_name=user.first_name,
        runner_last_name=user.last_name,
        runner_shirt_size=data.shirt_size,
        email_address=user.email.casefold(),
        whatsapp_number=data.whatsapp_number,
        run_leader_user_id=run.organiser_id,
        run_leader_email_address=run.organiser_email_address,
        run_id=run.id,
        runner_id=user.id,
    )
    db.add(booking)
    try:
        await db.commit()
        await db.refresh(booking)
    except IntegrityError as exc:
        await db.rollback()
        raise ConflictError("You have already joined this run.") from exc
    await _notify_organiser_of_join(db, run, user, background_tasks)
    if background_tasks is not None:
        background_tasks.add_task(
            send_run_joined_email,
            user.email,
            user.first_name,
            run.run_name or "Cityzens run",
            run.public_slug,
            whatsapp_group_link,
        )
    return JoinRunOut(
        booking=BookingOut.model_validate(booking),
        whatsapp_group_chat_link=whatsapp_group_link,
    )


async def list_participants(
    db: AsyncSession,
    run_id: int,
    user: User,
) -> list[BookingOut]:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    if not _can_manage_run(user, run):
        raise PermissionDeniedError()
    bookings = await repository.list_bookings(db, run_id)
    return [BookingOut.model_validate(booking) for booking in bookings]


async def leave_run(db: AsyncSession, run_id: int, user: User) -> None:
    if await repository.get_run(db, run_id) is None:
        raise NotFoundError("Run not found.")
    if not await repository.delete_booking(db, run_id, user.id):
        raise NotFoundError("You have not joined this run.")
    await db.commit()


async def add_participants(
    db: AsyncSession,
    run_id: int,
    data: ParticipantsRequest,
    user: User,
    background_tasks: BackgroundTasks | None = None,
) -> list[BookingOut]:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    if user.role not in RUN_STAFF_ROLES or not _can_staff_run(user, run):
        raise PermissionDeniedError()
    whatsapp_group_link = _whatsapp_group_link(run)
    entries = {entry.user_id: entry for entry in data.participants}
    users = await repository.get_users(db, list(entries))
    users_by_id = {participant.id: participant for participant in users}
    missing = sorted(set(entries) - set(users_by_id))
    if missing:
        raise NotFoundError(f"Users not found: {', '.join(map(str, missing))}.")
    existing = [
        participant_id
        for participant_id in entries
        if await repository.find_booking(db, run_id, participant_id)
    ]
    if existing:
        raise ConflictError(
            f"Users already booked on this run: {', '.join(map(str, existing))}."
        )

    bookings = []
    for participant_id, entry in entries.items():
        participant = users_by_id[participant_id]
        whatsapp = entry.whatsapp_number or participant.whatsapp_number
        if not whatsapp:
            raise ConflictError(
                f"User {participant_id} has no WhatsApp number; provide one."
            )
        booking = RunBooking(
            run_name=run.run_name,
            run_post_id=run.id,
            runner_user_id=participant.id,
            runner_first_name=participant.first_name,
            runner_last_name=participant.last_name,
            runner_shirt_size=entry.shirt_size,
            email_address=participant.email.casefold(),
            whatsapp_number=whatsapp,
            run_leader_user_id=run.organiser_id,
            run_leader_email_address=run.organiser_email_address,
            run_id=run.id,
            runner_id=participant.id,
        )
        db.add(booking)
        bookings.append(booking)
    try:
        await db.commit()
        for booking in bookings:
            await db.refresh(booking)
    except IntegrityError as exc:
        await db.rollback()
        raise ConflictError(
            "One or more users are already booked on this run."
        ) from exc
    await notification_service.deliver(
        db,
        list(users_by_id.values()),
        notification_type="run_invitation",
        title=f"You've been added to {run.run_name or 'a Cityzens run'}",
        body=(
            f"{user.first_name} {user.last_name} added you to "
            f"{run.run_name or 'a Cityzens run'}."
        ),
        href="/dashboard/runs",
        background_tasks=background_tasks,
        exclude_user_id=user.id,
        queue_email=False,
    )
    if background_tasks is not None:
        for participant in users_by_id.values():
            background_tasks.add_task(
                send_run_joined_email,
                participant.email,
                participant.first_name,
                run.run_name or "Cityzens run",
                run.public_slug,
                whatsapp_group_link,
            )
    return [BookingOut.model_validate(booking) for booking in bookings]


async def create_invitations(
    db: AsyncSession,
    run_id: int,
    data: InvitationsRequest,
    user: User,
    background_tasks: BackgroundTasks,
) -> list[InvitationCreated]:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    if user.role not in RUN_STAFF_ROLES or not _can_staff_run(user, run):
        raise PermissionDeniedError()
    whatsapp_group_link = _whatsapp_group_link(run)
    normalized = [str(email).casefold() for email in data.emails]
    registered = await repository.registered_emails(db, normalized)
    if registered:
        raise ConflictError(
            "These emails already belong to registered users: "
            + ", ".join(sorted(registered))
            + ". Add them through /participants instead."
        )
    existing = await repository.existing_invitations(db, run_id, normalized)
    if existing:
        raise ConflictError(
            "Invitations already exist for: " + ", ".join(sorted(existing)) + "."
        )

    expires_at = datetime.datetime.now(datetime.UTC) + INVITATION_LIFETIME
    invitations: list[RunInvitation] = []
    for email, email_normalized in zip(data.emails, normalized):
        invitations.append(
            RunInvitation(
                run_id=run.id,
                email=str(email),
                email_normalized=email_normalized,
                token=secrets.token_urlsafe(48),
                expires_at=expires_at,
                created_by_id=user.id,
            )
        )
    db.add_all(invitations)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ConflictError("One or more invitations already exist.") from exc
    for invitation in invitations:
        background_tasks.add_task(
            send_run_invitation_email,
            invitation.email,
            invitation.token,
            run.run_name or "Cityzens run",
            whatsapp_group_link,
        )
    return [
        InvitationCreated(email=invitation.email, expires_at=invitation.expires_at)
        for invitation in invitations
    ]


def _ensure_valid_invitation(invitation: RunInvitation) -> None:
    now = datetime.datetime.now(datetime.UTC)
    expires_at = invitation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=datetime.UTC)
    if invitation.is_revoked or invitation.used_at is not None:
        raise ConflictError("This invitation has already been used or revoked.")
    if expires_at <= now:
        raise ConflictError("This invitation has expired.")


async def get_invitation_details(
    db: AsyncSession,
    token: str,
) -> InvitationDetails:
    invitation = await repository.get_invitation(db, token)
    if invitation is None:
        raise NotFoundError("Invitation not found.")
    _ensure_valid_invitation(invitation)
    return InvitationDetails(
        email=invitation.email,
        expires_at=invitation.expires_at,
        run=_run_out(invitation.run),
    )


async def accept_invitation(
    db: AsyncSession,
    token: str,
    data: InvitationAcceptRequest,
) -> JoinRunOut:
    invitation = await repository.get_invitation(db, token, for_update=True)
    if invitation is None:
        raise NotFoundError("Invitation not found.")
    _ensure_valid_invitation(invitation)
    if not _is_upcoming_published(invitation.run):
        raise ConflictError("This run is no longer open for bookings.")
    whatsapp_group_link = _whatsapp_group_link(invitation.run)
    if await repository.registered_emails(db, [invitation.email_normalized]):
        raise ConflictError(
            "This email now belongs to a registered user; join while signed in."
        )

    booking = RunBooking(
        run_name=invitation.run.run_name,
        run_post_id=invitation.run.id,
        runner_shirt_size=data.shirt_size,
        email_address=invitation.email_normalized,
        whatsapp_number=data.whatsapp_number,
        run_leader_user_id=invitation.run.organiser_id,
        run_leader_email_address=invitation.run.organiser_email_address,
        run_id=invitation.run.id,
        runner_id=None,
    )
    invitation.used_at = datetime.datetime.now(datetime.UTC)
    db.add(booking)
    try:
        await db.commit()
        await db.refresh(booking)
    except IntegrityError as exc:
        await db.rollback()
        raise ConflictError("This invitation has already been accepted.") from exc
    return JoinRunOut(
        booking=BookingOut.model_validate(booking),
        whatsapp_group_chat_link=whatsapp_group_link,
    )


async def get_run_readings(
    db: AsyncSession,
    run_id: int,
    *,
    limit: int,
    offset: int,
    per_session: int | None = None,
) -> RunReadingsOut:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")

    sessions = await repository.list_sessions_for_run(db, run_id)
    session_ids = [session.id for session in sessions]
    readings_total = await repository.count_measurements_for_sessions(db, session_ids)

    if per_session is None:
        measurements = await repository.list_measurements_for_sessions(
            db, session_ids, limit=limit, offset=offset
        )
    else:
        # limit/offset don't apply — every session gets its own sample.
        measurements = await repository.sample_measurements_per_session(
            db, session_ids, per_session=per_session
        )

    by_session: dict[int, list[ReadingOut]] = defaultdict(list)
    for measurement in measurements:
        by_session[measurement.session_id].append(
            ReadingOut.model_validate(measurement)
        )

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
        readings_returned=len(measurements),
        limit=limit,
        offset=offset,
        per_session=per_session,
    )


async def get_run_observations(
    db: AsyncSession,
    run_id: int,
    *,
    limit: int,
    offset: int,
) -> RunObservationsOut:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")

    observations_total = await repository.count_hub_observations_on_date(db, run.date)
    observations = await repository.list_hub_observations_on_date(
        db, run.date, limit=limit, offset=offset
    )

    return RunObservationsOut(
        run_id=run.id,
        observations=[ObservationOut.model_validate(row) for row in observations],
        observations_total=observations_total,
        limit=limit,
        offset=offset,
    )


def _air_quality_facts(
    sessions,
    readings_count: int,
    mean: float | None,
    maximum: float | None,
    minimum: float | None,
    peak,
    stats_by_session,
    sampled_measurements,
) -> AirQualityFacts:
    names: list[str] = []
    seen: set[str] = set()
    starts = []
    ends = []
    readings_by_session = defaultdict(list)
    for measurement in sampled_measurements:
        if measurement.pm2_5 is not None:
            readings_by_session[measurement.session_id].append(
                SensorReadingPoint(
                    time=measurement.time,
                    pm2_5=brief_facts.rounded(measurement.pm2_5)
                    or float(measurement.pm2_5),
                    latitude=brief_facts.rounded(measurement.latitude, 5),
                    longitude=brief_facts.rounded(measurement.longitude, 5),
                )
            )
    sensor_facts: list[SensorFacts] = []
    for session in sessions:
        label = session.sensor_name or session.sensor_package_name
        if label and label not in seen:
            seen.add(label)
            names.append(label)
        if session.start_time_local is not None:
            starts.append(session.start_time_local)
        if session.end_time_local is not None:
            ends.append(session.end_time_local)
        count, sensor_mean, sensor_max, sensor_min = stats_by_session.get(
            session.id, (0, None, None, None)
        )
        sensor_duration = None
        if session.start_time_local is not None and session.end_time_local is not None:
            sensor_duration = max(
                0,
                int(
                    (session.end_time_local - session.start_time_local).total_seconds()
                    // 60
                ),
            )
        rounded_mean = brief_facts.rounded(sensor_mean)
        sensor_facts.append(
            SensorFacts(
                session_id=session.id,
                name=label or session.title or f"Sensor {len(sensor_facts) + 1}",
                readings_count=count,
                duration_minutes=sensor_duration,
                mean_pm2_5=rounded_mean,
                max_pm2_5=brief_facts.rounded(sensor_max),
                min_pm2_5=brief_facts.rounded(sensor_min),
                aqi_band=brief_facts.aqi_band(rounded_mean),
                readings=readings_by_session.get(session.id, []),
                has_data=count > 0,
            )
        )
    duration = None
    if starts and ends:
        duration = max(0, int((max(ends) - min(starts)).total_seconds() // 60))
    peak_out = None
    if peak is not None and peak.pm2_5 is not None:
        peak_out = PeakReading(
            pm2_5=brief_facts.rounded(peak.pm2_5) or float(peak.pm2_5),
            time=peak.time,
            latitude=brief_facts.rounded(peak.latitude, 5),
            longitude=brief_facts.rounded(peak.longitude, 5),
            air_quality=peak.pm2_5_airquality,
        )
    mean_pm = brief_facts.rounded(mean)
    return AirQualityFacts(
        sensor_count=len(sessions),
        sensor_names=names,
        sensors=sensor_facts,
        readings_count=readings_count,
        duration_minutes=duration,
        mean_pm2_5=mean_pm,
        max_pm2_5=brief_facts.rounded(maximum),
        min_pm2_5=brief_facts.rounded(minimum),
        aqi_band=brief_facts.aqi_band(mean_pm),
        peak=peak_out,
        has_data=readings_count > 0,
    )


def _observation_facts(rows, total: int) -> ObservationFacts:
    snippets: list[str] = []
    photos: list[str] = []
    type_labels: list[str] = []
    for row in rows:
        if row.observation_type_on_the_move:
            type_labels.append(row.observation_type_on_the_move)
        if row.description and len(snippets) < brief_facts.MAX_SNIPPETS:
            snippets.append(row.description.strip())
        url = brief_facts.spotteron_image_url(row.image)
        if url and url not in photos and len(photos) < brief_facts.MAX_PHOTOS:
            photos.append(url)
        for path in row.images_path or []:
            extra = brief_facts.spotteron_image_url(path)
            if extra and extra not in photos and len(photos) < brief_facts.MAX_PHOTOS:
                photos.append(extra)
    type_counts = [
        TagCount(label=label, count=count)
        for label, count in Counter(type_labels).most_common(brief_facts.MAX_TAGS)
    ]
    return ObservationFacts(
        total=total,
        positive_tags=brief_facts.count_tags(
            [row.positive_features_spot for row in rows]
        ),
        negative_tags=brief_facts.count_tags(
            [row.negative_features_spot for row in rows]
        ),
        types=type_counts,
        snippets=snippets,
        photo_urls=photos,
        positive_highlights=brief_facts.highlights(rows, positive=True),
        negative_highlights=brief_facts.highlights(rows, positive=False),
        has_data=total > 0,
    )


async def get_brief_facts(db: AsyncSession, run_id: int) -> BriefFactsOut:
    run = await repository.get_run_for_brief(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")

    counts, _ = await repository.booking_metadata(db, [run.id])
    sessions = await repository.list_sessions_for_run(db, run.id)
    session_ids = [session.id for session in sessions]
    (
        readings_count,
        mean,
        maximum,
        minimum,
    ) = await repository.measurement_stats_for_sessions(db, session_ids)
    stats_by_session = await repository.measurement_stats_by_session(db, session_ids)
    sampled_measurements = await repository.sample_measurements_per_session(
        db, session_ids, per_session=180
    )
    peak = await repository.peak_measurement_for_sessions(db, session_ids)
    # Same set the data portal shows: hub-activity observations on the run date.
    observations_total = await repository.count_hub_observations_on_date(db, run.date)
    observations = []
    offset = 0
    while len(observations) < observations_total:
        page = await repository.list_hub_observations_on_date(
            db, run.date, limit=10_000, offset=offset
        )
        if not page:
            break
        observations.extend(page)
        offset += len(page)
    organiser = run.organiser
    return BriefFactsOut(
        run_id=run.id,
        run_name=run.run_name,
        run_description=run.run_description,
        run_image=s3.public_run_image_url(run.run_image),
        date=run.date,
        starting_time=run.starting_time,
        city=run.city,
        country=run.country,
        starting_address=run.starting_address,
        hub_name=run.hub.hub_name if run.hub is not None else None,
        project_name=run.project.name if run.project is not None else None,
        organiser_name=brief_facts.display_name(
            organiser.first_name if organiser else None,
            organiser.last_name if organiser else None,
        ),
        distance_km=run.run_distance,
        participant_count=counts.get(run.id, 0),
        air_quality=_air_quality_facts(
            sessions,
            readings_count,
            mean,
            maximum,
            minimum,
            peak,
            stats_by_session,
            sampled_measurements,
        ),
        observations=_observation_facts(observations, observations_total),
        heat=summarise_heat(await repository.list_heat_for_run(db, run.id)),
    )


async def get_heat_data(db: AsyncSession, run_id: int) -> HeatReadingsOut:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    rows = await repository.list_heat_for_run(db, run_id)
    return HeatReadingsOut(
        run_id=run.id,
        summary=summarise_heat(rows),
        points=[HeatPointOut.model_validate(row) for row in rows],
    )


async def upload_heat_data(
    db: AsyncSession,
    run_id: int,
    data: HeatUploadRequest,
) -> HeatReadingsOut:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    await repository.replace_heat_for_sensor(
        db,
        run.id,
        data.sensor_package_name,
        [point.model_dump() for point in data.points],
    )
    return await get_heat_data(db, run.id)


async def draft_brief(db: AsyncSession, run_id: int) -> BriefDraftOut:
    facts = await get_brief_facts(db, run_id)
    narrative = await brief_llm.draft_narrative(facts)
    return BriefDraftOut(facts=facts, narrative=narrative)


async def _cover_image(url: str | None) -> bytes | None:
    """Read the run's own image straight from S3, skipping the media redirect."""
    object_key = s3.run_image_key_from_url(url)
    if object_key is None:
        return None
    try:
        return await run_in_threadpool(s3.fetch_run_image, object_key)
    except (ValueError, s3.S3ConfigurationError, s3.S3DownloadError):
        logger.warning(
            "Could not read the run image for the brief cover", exc_info=True
        )
        return None


async def export_brief(
    db: AsyncSession,
    run_id: int,
    narrative: BriefNarrative,
) -> tuple[bytes, str]:
    facts = await get_brief_facts(db, run_id)
    cover_image = await _cover_image(facts.run_image)
    observation_images: list[bytes] = []
    safe_urls = [
        url
        for url in facts.observations.photo_urls[:4]
        if url.startswith("https://dl.spotteron.com/")
    ]
    if safe_urls:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            for url in safe_urls:
                try:
                    response = await client.get(url)
                    content_type = response.headers.get("content-type", "")
                    if (
                        response.is_success
                        and content_type.startswith("image/")
                        and len(response.content) <= 8_000_000
                    ):
                        observation_images.append(response.content)
                except httpx.HTTPError:
                    # Photos support the evidence but must never block export.
                    continue
    payload = brief_pptx.build_pptx(
        facts,
        narrative,
        observation_images=observation_images,
        cover_image=cover_image,
    )
    return payload, brief_pptx.filename_for(facts)
