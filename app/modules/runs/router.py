"""
Runs module router.

Public endpoints (no auth):
- GET /runs
- GET /runs/{run_id}/readings
- GET /runs/{run_id}/observations

Insight brief (authenticated brief authors):
- GET /runs/{run_id}/brief/facts
- POST /runs/{run_id}/brief/draft
- POST /runs/{run_id}/brief/export

Story map (read: brief authors; photos: the run's hub coordinator and up):
- GET /runs/{run_id}/story
- POST /runs/{run_id}/story/photos/presign  (browser then uploads to S3 directly)
- POST /runs/{run_id}/story/photos
- PATCH /runs/{run_id}/story/photos/{photo_id}
- DELETE /runs/{run_id}/story/photos/{photo_id}
"""

import datetime
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)

from app.core.deps import CurrentUser, DbSession, OptionalCurrentUser, require_role
from app.models.story import StorySlot
from app.models.user import Role, User
from app.modules.media.schemas import PresignUploadResponse
from app.modules.rbac.permissions import BRIEF_GENERATOR_ROLES
from app.modules.runs import service, story
from app.modules.runs.google_route_import import (
    RouteImportError,
    RouteRoutingError,
    import_google_route,
)
from app.modules.runs.schemas import (
    AircastSyncOut,
    AircastSyncRequest,
    AssignableSensorOut,
    BookingOut,
    BriefDraftOut,
    BriefExportIn,
    BriefFactsOut,
    GoogleRouteImportOut,
    HeatReadingsOut,
    HeatUploadRequest,
    GoogleRouteImportRequest,
    InvitationAcceptRequest,
    InvitationCreated,
    InvitationDetails,
    InvitationsRequest,
    JoinRunOut,
    JoinRunRequest,
    ParticipantsRequest,
    RunCreate,
    RunDecisionOut,
    RunFilters,
    RunObservationsOut,
    RunOut,
    RunReadingsOut,
    RunStoryOut,
    RunUpdate,
    StoryPhotoCreate,
    StoryPhotoPresign,
    StoryPhotoUpdate,
)

router = APIRouter(prefix="/runs", tags=["runs"])
BriefAuthor = Annotated[User, Depends(require_role(*BRIEF_GENERATOR_ROLES))]
RunCreator = Annotated[User, Depends(require_role(*service.RUN_CREATOR_ROLES))]


@router.get("", response_model=list[RunOut])
async def list_runs(
    db: DbSession,
    current_user: OptionalCurrentUser,
    hub_id: int | None = Query(default=None, gt=0),
    country: str | None = Query(default=None, min_length=1),
    project_id: int | None = Query(default=None, gt=0),
    from_date: datetime.date | None = None,
    to_date: datetime.date | None = None,
    personal: bool = Query(
        default=False,
        description=(
            "Only runs attended by the authenticated user, plus runs in their "
            "hub when they are run-management staff."
        ),
    ),
    upcoming: bool = Query(
        default=True,
        description=(
            "Only runs dated after today (UTC). A run becomes past at 00:00 UTC "
            "on its own date, so that day is already in the archive. Set false "
            "to include completed runs, as the data portal does."
        ),
    ),
):
    return await service.list_runs(
        db,
        RunFilters(
            hub_id=hub_id,
            country=country,
            project_id=project_id,
            from_date=from_date,
            to_date=to_date,
            personal=personal,
            upcoming=upcoming,
        ),
        current_user,
    )


@router.get("/mine", response_model=list[RunOut])
async def list_my_runs(db: DbSession, current_user: CurrentUser):
    return await service.list_my_runs(db, current_user)


@router.get("/pending", response_model=list[RunOut])
async def list_pending_runs(db: DbSession, current_user: CurrentUser):
    return await service.list_pending_runs(db, current_user)


@router.get("/sensors", response_model=list[AssignableSensorOut])
async def list_assignable_sensors(
    db: DbSession,
    current_user: CurrentUser,
    hub_id: int | None = Query(default=None, gt=0),
):
    return await service.list_assignable_sensors(
        db,
        current_user,
        hub_id=hub_id,
    )


@router.post("/import-google-route", response_model=GoogleRouteImportOut)
async def import_route_from_google_maps(
    data: GoogleRouteImportRequest,
    _current_user: RunCreator,
):
    try:
        route = await import_google_route(str(data.url))
    except RouteImportError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except RouteRoutingError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    return GoogleRouteImportOut(route=route)


@router.get("/by-slug/{slug}", response_model=RunOut)
async def get_run_by_slug(
    slug: str,
    db: DbSession,
    current_user: OptionalCurrentUser,
):
    return await service.get_run_by_slug(db, slug, current_user)


@router.get("/invitations/{token}", response_model=InvitationDetails)
async def get_invitation(token: str, db: DbSession):
    return await service.get_invitation_details(db, token)


@router.post(
    "/invitations/{token}/accept",
    response_model=JoinRunOut,
    status_code=status.HTTP_201_CREATED,
)
async def accept_invitation(
    token: str,
    data: InvitationAcceptRequest,
    db: DbSession,
):
    return await service.accept_invitation(db, token, data)


@router.post("", response_model=RunOut, status_code=status.HTTP_201_CREATED)
async def create_run(
    data: RunCreate,
    db: DbSession,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    return await service.create_run(db, data, current_user, background_tasks)


@router.patch("/{run_id}", response_model=RunOut)
async def update_run(
    run_id: int,
    data: RunUpdate,
    db: DbSession,
    current_user: CurrentUser,
):
    return await service.update_run(db, run_id, data, current_user)


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_run(run_id: int, db: DbSession, current_user: CurrentUser):
    await service.delete_run(db, run_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{run_id}/aircast-sync",
    response_model=AircastSyncOut,
    dependencies=[Depends(require_role(Role.ADMIN))],
)
async def pull_aircast_data(
    run_id: int,
    data: AircastSyncRequest,
    db: DbSession,
    background_tasks: BackgroundTasks,
):
    """Queue a pull of the selected sensors for this run's date.

    The sync call runs after this response. Each device pair is
    [sensor_package_name, run id]. The date and run id come from the stored
    run, not from the request body.
    """

    return await service.pull_aircast_data(db, run_id, data, background_tasks)


@router.post("/{run_id}/approve", response_model=RunDecisionOut)
async def approve_run(
    run_id: int,
    db: DbSession,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    return await service.decide_run(
        db, run_id, current_user, approve=True, background_tasks=background_tasks
    )


@router.post("/{run_id}/reject", response_model=RunDecisionOut)
async def reject_run(
    run_id: int,
    db: DbSession,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    return await service.decide_run(
        db,
        run_id,
        current_user,
        approve=False,
        background_tasks=background_tasks,
    )


@router.post(
    "/{run_id}/join",
    response_model=JoinRunOut,
    status_code=status.HTTP_201_CREATED,
)
async def join_run(
    run_id: int,
    data: JoinRunRequest,
    db: DbSession,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    return await service.join_run(db, run_id, data, current_user, background_tasks)


@router.delete("/{run_id}/join", status_code=status.HTTP_204_NO_CONTENT)
async def leave_run(run_id: int, db: DbSession, current_user: CurrentUser):
    await service.leave_run(db, run_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{run_id}/participants", response_model=list[BookingOut])
async def list_participants(run_id: int, db: DbSession, current_user: CurrentUser):
    return await service.list_participants(db, run_id, current_user)


@router.post(
    "/{run_id}/participants",
    response_model=list[BookingOut],
    status_code=status.HTTP_201_CREATED,
)
async def add_participants(
    run_id: int,
    data: ParticipantsRequest,
    db: DbSession,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    return await service.add_participants(
        db,
        run_id,
        data,
        current_user,
        background_tasks,
    )


@router.post(
    "/{run_id}/invitations",
    response_model=list[InvitationCreated],
    status_code=status.HTTP_201_CREATED,
)
async def create_invitations(
    run_id: int,
    data: InvitationsRequest,
    background_tasks: BackgroundTasks,
    db: DbSession,
    current_user: CurrentUser,
):
    return await service.create_invitations(
        db, run_id, data, current_user, background_tasks
    )


@router.get("/{run_id}/readings", response_model=RunReadingsOut)
async def get_run_readings(
    run_id: int,
    db: DbSession,
    limit: int = Query(default=2000, ge=1, le=10000),
    offset: int = Query(default=0, ge=0),
    per_session: int | None = Query(
        default=None,
        ge=1,
        le=5000,
        description=(
            "Return an evenly spaced sample of at most this many readings from "
            "each session, so every sensor is represented. Overrides limit/offset."
        ),
    ),
):
    return await service.get_run_readings(
        db, run_id, limit=limit, offset=offset, per_session=per_session
    )


@router.get("/{run_id}/heat", response_model=HeatReadingsOut)
async def get_heat_data(run_id: int, db: DbSession):
    return await service.get_heat_data(db, run_id)


@router.put(
    "/{run_id}/heat",
    response_model=HeatReadingsOut,
    dependencies=[Depends(require_role(Role.ADMIN))],
)
async def upload_heat_data(run_id: int, data: HeatUploadRequest, db: DbSession):
    """Replace heat points for this run and AirBeam. Other AirBeams stay."""

    return await service.upload_heat_data(db, run_id, data)


@router.get("/{run_id}/observations", response_model=RunObservationsOut)
async def get_run_observations(
    run_id: int,
    db: DbSession,
    limit: int = Query(default=500, ge=1, le=10000),
    offset: int = Query(default=0, ge=0),
):
    return await service.get_run_observations(db, run_id, limit=limit, offset=offset)


@router.get("/{run_id}/brief/facts", response_model=BriefFactsOut)
async def get_brief_facts(run_id: int, db: DbSession, _: BriefAuthor):
    return await service.get_brief_facts(db, run_id)


@router.post("/{run_id}/brief/draft", response_model=BriefDraftOut)
async def draft_brief(run_id: int, db: DbSession, _: BriefAuthor):
    return await service.draft_brief(db, run_id)


@router.post("/{run_id}/brief/export")
async def export_brief(
    run_id: int,
    data: BriefExportIn,
    db: DbSession,
    _: BriefAuthor,
):
    payload, filename = await service.export_brief(db, run_id, data)
    return Response(
        content=payload,
        media_type=(
            "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        ),
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{run_id}/story", response_model=RunStoryOut)
async def get_run_story(run_id: int, db: DbSession, _: BriefAuthor):
    """The run's story photos and whether its story map can open."""

    return await story.get_story(db, run_id)


@router.post("/{run_id}/story/photos/presign", response_model=PresignUploadResponse)
async def presign_story_photo(
    run_id: int,
    data: StoryPhotoPresign,
    db: DbSession,
    current_user: CurrentUser,
):
    """An S3 POST policy so the browser uploads the photo straight to S3."""

    return await story.presign_story_photo(db, run_id, current_user, data)


@router.post(
    "/{run_id}/story/photos",
    response_model=RunStoryOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_story_photo(
    run_id: int,
    data: StoryPhotoCreate,
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
):
    """Add a photo already uploaded with a presigned POST."""

    return await story.add_story_photo(
        db,
        run_id,
        current_user,
        slot=StorySlot(data.slot),
        caption=data.caption,
        object_key=data.object_key,
        stable_url_for=lambda key: str(request.url_for("get_run_image", object_key=key)),
    )


@router.patch("/{run_id}/story/photos/{photo_id}", response_model=RunStoryOut)
async def update_story_photo(
    run_id: int,
    photo_id: int,
    data: StoryPhotoUpdate,
    db: DbSession,
    current_user: CurrentUser,
):
    return await story.update_story_photo(db, run_id, photo_id, current_user, data)


@router.delete("/{run_id}/story/photos/{photo_id}", response_model=RunStoryOut)
async def delete_story_photo(
    run_id: int,
    photo_id: int,
    db: DbSession,
    current_user: CurrentUser,
):
    return await story.delete_story_photo(db, run_id, photo_id, current_user)
