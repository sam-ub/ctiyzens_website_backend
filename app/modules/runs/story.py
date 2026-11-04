"""Story map photos for a run.

Hub coordinators upload the photos (compulsory start and end group photos,
optional captioned photos of the data collection). The data portal opens the
story map once both compulsory slots are filled and the run has a GPS track;
the rest of the story (route, PM2.5, hotspots, observations) comes from the
run's own data in the browser.
"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.exceptions import (
    AppError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
)
from app.models.run import Run
from app.models.story import REQUIRED_STORY_SLOTS, RunStoryPhoto, StorySlot
from app.models.user import Role, User
from app.modules.media import s3
from app.modules.runs import repository
from app.modules.runs.schemas import (
    STORY_CAPTION_MAX,
    RunStoryOut,
    StoryPhotoOut,
    StoryPhotoUpdate,
    StoryRunOut,
)

logger = logging.getLogger(__name__)

#: Most photos one run's story can hold, across every slot.
MAX_STORY_PHOTOS = 40


class StoryValidationError(AppError):
    status_code = 422


def can_edit_story(user: User, run: Run) -> bool:
    """Hub coordinators of the run's hub, hub supervisors and admins."""

    if user.role in {Role.ADMIN, Role.HUB_SUPERVISOR}:
        return True
    return (
        user.role == Role.HUB_COORDINATOR
        and user.hub_id is not None
        and run.hub_ref_id == user.hub_id
    )


def missing_slots(photos: list[RunStoryPhoto]) -> list[str]:
    filled = {photo.slot for photo in photos}
    return [slot.value for slot in REQUIRED_STORY_SLOTS if slot.value not in filled]


def story_run_out(run: Run, participant_count: int) -> StoryRunOut:
    hub = run.__dict__.get("hub")
    project = run.__dict__.get("project")
    return StoryRunOut(
        id=run.id,
        name=run.run_name,
        description=run.run_description,
        date=run.date,
        starting_time=run.starting_time,
        starting_address=run.starting_address,
        city=run.city,
        country=run.country,
        hub_name=hub.hub_name if hub is not None else None,
        project_name=project.name if project is not None else None,
        distance_km=run.run_distance,
        participant_count=participant_count,
    )


def story_out(
    run: StoryRunOut,
    photos: list[RunStoryPhoto],
    has_gps_track: bool,
) -> RunStoryOut:
    missing = missing_slots(photos)
    return RunStoryOut(
        run_id=run.id,
        run=run,
        photos=[
            StoryPhotoOut.model_validate(photo).model_copy(
                update={"image_url": s3.public_run_image_url(photo.image_url) or photo.image_url}
            )
            for photo in photos
        ],
        has_gps_track=has_gps_track,
        missing_slots=missing,
        ready=has_gps_track and not missing,
    )


def clean_caption(slot: StorySlot, caption: str | None) -> str | None:
    """Captions are optional on group photos and required on process photos."""

    value = (caption or "").strip() or None
    if value is not None and len(value) > STORY_CAPTION_MAX:
        raise StoryValidationError(f"Keep the caption under {STORY_CAPTION_MAX} characters.")
    if slot == StorySlot.PROCESS and value is None:
        raise StoryValidationError("Add a caption to say what this photo shows.")
    return value


async def _run_or_404(db: AsyncSession, run_id: int) -> Run:
    run = await repository.get_run(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    return run


async def _editable_run(db: AsyncSession, run_id: int, user: User) -> Run:
    run = await _run_or_404(db, run_id)
    if not can_edit_story(user, run):
        raise PermissionDeniedError(
            "Only the hub coordinator for this run's hub can manage its story photos."
        )
    return run


async def get_story(db: AsyncSession, run_id: int) -> RunStoryOut:
    run = await repository.get_run_for_brief(db, run_id)
    if run is None:
        raise NotFoundError("Run not found.")
    counts, _ = await repository.booking_metadata(db, [run.id])
    photos = await repository.list_story_photos(db, run.id)
    return story_out(
        story_run_out(run, counts.get(run.id, 0)),
        photos,
        await repository.has_gps_track(db, run.id),
    )


async def add_story_photo(
    db: AsyncSession,
    run_id: int,
    user: User,
    *,
    slot: StorySlot,
    caption: str | None,
    content: bytes,
    stable_url_for,
) -> RunStoryOut:
    """Store one photo and return the run's updated story.

    ``stable_url_for(object_key)`` builds the API's public run-image URL; the
    router passes it in because only the request knows the API's own host.
    """

    run = await _editable_run(db, run_id, user)
    cleaned = clean_caption(slot, caption)
    existing = await repository.list_story_photos(db, run.id)
    if len(existing) >= MAX_STORY_PHOTOS:
        raise StoryValidationError(
            f"A story can hold up to {MAX_STORY_PHOTOS} photos. Remove one first."
        )

    try:
        object_key = await run_in_threadpool(
            s3.store_run_story_image, run.run_name or f"run-{run.id}", content
        )
    except ValueError as exc:
        raise StoryValidationError(
            "Choose a valid JPG, PNG, WebP or AVIF image up to 10 MB."
        ) from exc
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise ServiceUnavailableError("Media uploads are not configured.") from exc
    except s3.S3UploadError as exc:
        logger.exception("Could not store story photo in S3")
        raise ServiceUnavailableError("Media upload service is unavailable.") from exc

    db.add(
        RunStoryPhoto(
            run_id=run.id,
            slot=slot.value,
            caption=cleaned,
            image_url=stable_url_for(object_key),
            object_key=object_key,
            uploaded_by_id=user.id,
        )
    )
    await db.commit()
    return await get_story(db, run.id)


async def update_story_photo(
    db: AsyncSession,
    run_id: int,
    photo_id: int,
    user: User,
    data: StoryPhotoUpdate,
) -> RunStoryOut:
    await _editable_run(db, run_id, user)
    photo = await repository.get_story_photo(db, run_id, photo_id)
    if photo is None:
        raise NotFoundError("Story photo not found.")
    photo.caption = clean_caption(StorySlot(photo.slot), data.caption)
    await db.commit()
    return await get_story(db, run_id)


async def delete_story_photo(
    db: AsyncSession,
    run_id: int,
    photo_id: int,
    user: User,
) -> RunStoryOut:
    await _editable_run(db, run_id, user)
    photo = await repository.get_story_photo(db, run_id, photo_id)
    if photo is None:
        raise NotFoundError("Story photo not found.")
    object_key = photo.object_key
    await db.delete(photo)
    await db.commit()
    try:
        await run_in_threadpool(s3.delete_run_image, object_key)
    except (ValueError, s3.S3ConfigurationError, s3.S3UploadError):
        # The row is gone, so the story no longer shows it; an orphaned
        # object only costs storage.
        logger.warning("Could not delete story photo object %s", object_key)
    return await get_story(db, run_id)
