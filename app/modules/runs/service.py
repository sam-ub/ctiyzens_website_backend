"""
Business logic for the runs module.
"""
import datetime
import json
import math
import secrets
from collections import Counter, defaultdict
from itertools import pairwise

from fastapi import BackgroundTasks
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    UnauthorizedError,
)
from app.models.run import Run, RunBooking, RunInvitation
from app.models.user import Role, User
from app.modules.runs import brief_facts, brief_llm, brief_pptx, repository
from app.modules.runs.schemas import (
    AirQualityFacts,
    BookingOut,
    BriefDraftOut,
    BriefFactsOut,
    BriefNarrative,
    DeviceOut,
    InvitationAcceptRequest,
    InvitationCreated,
    InvitationDetails,
    InvitationsRequest,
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
    SessionReadingsOut,
    TagCount,
)
from app.tasks.email import send_run_invitation_email
from app.tasks.spotteron import publish_run_to_spotteron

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


def _run_out(
    run: Run,
    *,
    participant_count: int = 0,
    is_joined: bool = False,
) -> RunOut:
    hub = run.__dict__.get("hub")
    return RunOut.model_validate(run).model_copy(
        update={
            "hub_name": hub.hub_name if hub is not None else None,
            "participant_count": participant_count,
            "is_joined": is_joined,
        }
    )


async def _runs_out(
    db: AsyncSession,
    runs: list[Run],
    *,
    user_id: int | None = None,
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


def _ensure_hub_scoped(user: User, hub_id: int) -> None:
    if user.hub_id is None or user.hub_id != hub_id:
        raise PermissionDeniedError("You may only manage runs in your own hub.")


def _can_manage_run(user: User, run: Run) -> bool:
    if user.role in {Role.ADMIN, Role.HUB_SUPERVISOR}:
        return True
    if user.role == Role.HUB_COORDINATOR:
        return user.hub_id is not None and run.hub_ref_id == user.hub_id
    if user.role == Role.RUN_LEADER:
        return run.organiser_id == user.id
    return False


def _can_staff_run(user: User, run: Run) -> bool:
    if user.role in {Role.ADMIN, Role.HUB_SUPERVISOR}:
        return True
    return (
        user.role == Role.HUB_COORDINATOR
        and user.hub_id is not None
        and run.hub_ref_id == user.hub_id
    )


def _is_upcoming_published(run: Run) -> bool:
    return (
        run.cct_status in repository.PUBLISHED_STATUSES
        and run.date is not None
        and run.date >= datetime.datetime.now(datetime.UTC).date()
    )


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
        user.hub_id
        if user is not None and user.role in RUN_STAFF_ROLES
        else None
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
    return await _runs_out(db, runs, user_id=user.id)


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
    return await _runs_out(db, runs, user_id=user.id)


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
    coordinates = _route_coordinates(data.route)
    last_lon, last_lat = coordinates[-1][:2]
    run = Run(
        run_name=data.run_name,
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
        whatsapp_group_chat_link=(
            str(data.whatsapp_link) if data.whatsapp_link else None
        ),
        cct_status=(
            "pending" if user.role == Role.RUN_LEADER else PUBLISHED_STATUS
        ),
        cct_created=datetime.datetime.now(datetime.UTC).replace(tzinfo=None),
    )
    run.hub = hub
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
    return _run_out(run, participant_count=1, is_joined=True)


async def update_run(
    db: AsyncSession,
    run_id: int,
    data: RunUpdate,
    user: User,
) -> RunOut:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    if run.cct_status not in repository.EDITABLE_STATUSES:
        raise ConflictError("Only pending, draft, changes-requested, or rejected runs can be edited.")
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
    counts, joined = await repository.booking_metadata(
        db, [run.id], runner_id=user.id
    )
    return _run_out(
        run,
        participant_count=counts.get(run.id, 0),
        is_joined=run.id in joined,
    )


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
    run.cct_status = PUBLISHED_STATUS if approve else REJECTED_STATUS
    run.cct_modified = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    await db.commit()
    if approve:
        _queue_spotteron_publish(background_tasks, run)
    return RunDecisionOut(id=run.id, status=run.cct_status)


async def join_run(
    db: AsyncSession,
    run_id: int,
    data: JoinRunRequest,
    user: User,
) -> BookingOut:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    if not _is_upcoming_published(run):
        raise ConflictError("Only published upcoming runs can be joined.")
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
    return BookingOut.model_validate(booking)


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
) -> list[BookingOut]:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    if user.role not in RUN_STAFF_ROLES or not _can_staff_run(user, run):
        raise PermissionDeniedError()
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
        raise ConflictError("One or more users are already booked on this run.") from exc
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
) -> BookingOut:
    invitation = await repository.get_invitation(db, token, for_update=True)
    if invitation is None:
        raise NotFoundError("Invitation not found.")
    _ensure_valid_invitation(invitation)
    if not _is_upcoming_published(invitation.run):
        raise ConflictError("This run is no longer open for bookings.")
    if (
        await repository.registered_emails(
            db, [invitation.email_normalized]
        )
    ):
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
    return BookingOut.model_validate(booking)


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

    observations_total = await repository.count_observations_for_run(db, run_id)
    observations = await repository.list_observations_for_run(
        db, run_id, limit=limit, offset=offset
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
) -> AirQualityFacts:
    names: list[str] = []
    seen: set[str] = set()
    starts = []
    ends = []
    for session in sessions:
        label = session.sensor_name or session.sensor_package_name
        if label and label not in seen:
            seen.add(label)
            names.append(label)
        if session.start_time_local is not None:
            starts.append(session.start_time_local)
        if session.end_time_local is not None:
            ends.append(session.end_time_local)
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
        positive_tags=brief_facts.count_tags([row.positive_features_spot for row in rows]),
        negative_tags=brief_facts.count_tags([row.negative_features_spot for row in rows]),
        types=type_counts,
        snippets=snippets,
        photo_urls=photos,
        has_data=total > 0,
    )


async def get_brief_facts(db: AsyncSession, run_id: int) -> BriefFactsOut:
    run = await repository.get_run_for_brief(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")

    counts, _ = await repository.booking_metadata(db, [run.id])
    sessions = await repository.list_sessions_for_run(db, run.id)
    session_ids = [session.id for session in sessions]
    readings_count, mean, maximum, minimum = await repository.measurement_stats_for_sessions(
        db, session_ids
    )
    peak = await repository.peak_measurement_for_sessions(db, session_ids)
    observations_total = await repository.count_observations_for_run(db, run.id)
    observations = await repository.list_observations_for_run(
        db, run.id, limit=500, offset=0
    )
    organiser = run.organiser
    return BriefFactsOut(
        run_id=run.id,
        run_name=run.run_name,
        run_description=run.run_description,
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
            sessions, readings_count, mean, maximum, minimum, peak
        ),
        observations=_observation_facts(observations, observations_total),
    )


async def draft_brief(db: AsyncSession, run_id: int) -> BriefDraftOut:
    facts = await get_brief_facts(db, run_id)
    narrative = await brief_llm.draft_narrative(facts)
    return BriefDraftOut(facts=facts, narrative=narrative)


async def export_brief(
    db: AsyncSession,
    run_id: int,
    narrative: BriefNarrative,
) -> tuple[bytes, str]:
    facts = await get_brief_facts(db, run_id)
    payload = brief_pptx.build_pptx(facts, narrative)
    return payload, brief_pptx.filename_for(facts)
