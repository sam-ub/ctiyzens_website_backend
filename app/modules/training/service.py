"""Training progress rules and role-capability promotion."""

import datetime
from urllib.parse import urlsplit

from fastapi import BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError, NotFoundError, PermissionDeniedError
from app.models.training import TrainingProgress
from app.models.user import User
from app.modules.training import certificate, repository
from app.modules.training.curriculum import ITEMS_BY_ID, TRACK_ITEM_IDS
from app.modules.training.schemas import (
    QuizAttemptCreate,
    QuizAttemptOut,
    TrainingProgressOut,
)
from app.tasks.email import send_training_certificate_email

QUIZ_PASS_PERCENT = 80
QUIZ_QUESTION_COUNT = 5


def _completed_ids(rows: list[TrainingProgress]) -> set[str]:
    return {row.item_id for row in rows if row.completed_at is not None}


def _out(rows: list[TrainingProgress]) -> TrainingProgressOut:
    return TrainingProgressOut(
        completed_item_ids=sorted(_completed_ids(rows)),
        quiz_attempts={
            row.item_id: QuizAttemptOut(
                score=row.score or 0,
                total=row.total or 0,
                passed=bool(row.passed),
                completed_at=row.completed_at,
            )
            for row in rows
            if row.item_kind == "quiz" and row.score is not None and row.total is not None
        },
    )


def _item(item_id: str, expected_kind: str):
    item = ITEMS_BY_ID.get(item_id)
    if item is None or item.kind != expected_kind:
        raise AppError(f"Unknown training {expected_kind}: {item_id}")
    return item


def _ensure_unlocked(item_track_id: str, completed: set[str]) -> None:
    if item_track_id != "run-leader":
        return
    if TRACK_ITEM_IDS["run-tracker"].issubset(completed):
        return
    raise PermissionDeniedError(
        "Complete the Run Tracker training before starting Run Leader training."
    )


def _promote_completed_tracks(user: User, completed: set[str]) -> None:
    if TRACK_ITEM_IDS["run-tracker"].issubset(completed):
        user.run_tracker = True
    if TRACK_ITEM_IDS["run-leader"].issubset(completed):
        user.run_leader = True


def _recipient_name(user: User) -> str:
    return f"{user.first_name} {user.last_name}".strip() or user.email


def _awarded_on(rows: list[TrainingProgress], track_id: str) -> datetime.date:
    """The day the last item of the track was ticked off."""
    stamps = [
        row.completed_at
        for row in rows
        if row.item_id in TRACK_ITEM_IDS[track_id] and row.completed_at is not None
    ]
    if not stamps:
        return datetime.datetime.now(datetime.UTC).date()
    return max(stamps).date()


def _render_certificate(
    user: User,
    track: certificate.TrackCertificate,
    rows: list[TrainingProgress],
) -> tuple[bytes, str]:
    recipient = _recipient_name(user)
    awarded_on = _awarded_on(rows, track.track_id)
    pdf = certificate.build_certificate_pdf(
        recipient=recipient,
        track=track,
        awarded_on=awarded_on,
        reference=certificate.certificate_id(track, user.id, awarded_on),
        site_url=urlsplit(settings.FRONTEND_URL).hostname or "",
    )
    return pdf, certificate.certificate_filename(track, recipient)


def _queue_certificate_emails(
    background_tasks: BackgroundTasks | None,
    user: User,
    rows: list[TrainingProgress],
    completed_before: set[str],
) -> None:
    """Mail the certificate the once, on the request that finishes a track."""
    if background_tasks is None:
        return
    completed_now = _completed_ids(rows)
    for track_id, item_ids in TRACK_ITEM_IDS.items():
        if not item_ids.issubset(completed_now) or item_ids.issubset(completed_before):
            continue
        track = certificate.track_certificate(track_id)
        if track is None:
            continue
        pdf, filename = _render_certificate(user, track, rows)
        background_tasks.add_task(
            send_training_certificate_email,
            user.email,
            user.first_name,
            track.credential,
            track.track_id,
            pdf,
            filename,
        )


async def build_certificate(
    db: AsyncSession,
    user: User,
    track_id: str,
) -> tuple[bytes, str]:
    track = certificate.track_certificate(track_id)
    if track is None:
        raise NotFoundError(f"Unknown training track: {track_id}")

    rows = await repository.list_progress(db, user.id)
    if not TRACK_ITEM_IDS[track_id].issubset(_completed_ids(rows)):
        raise PermissionDeniedError(
            f"Finish every {track.credential} lesson and knowledge check to earn "
            "this certificate."
        )
    return _render_certificate(user, track, rows)


async def get_progress(
    db: AsyncSession,
    user: User,
) -> TrainingProgressOut:
    return _out(await repository.list_progress(db, user.id))


async def complete_lesson(
    db: AsyncSession,
    user: User,
    item_id: str,
    background_tasks: BackgroundTasks | None = None,
) -> TrainingProgressOut:
    item = _item(item_id, "lesson")
    existing = await repository.list_progress(db, user.id)
    completed_before = _completed_ids(existing)
    _ensure_unlocked(item.track_id, completed_before)

    await repository.complete_lesson(db, user_id=user.id, item_id=item_id)
    rows = await repository.list_progress(db, user.id)
    _promote_completed_tracks(user, _completed_ids(rows))
    await db.commit()
    _queue_certificate_emails(background_tasks, user, rows, completed_before)
    return _out(rows)


async def record_quiz_attempt(
    db: AsyncSession,
    user: User,
    item_id: str,
    data: QuizAttemptCreate,
    background_tasks: BackgroundTasks | None = None,
) -> TrainingProgressOut:
    item = _item(item_id, "quiz")
    if data.total != QUIZ_QUESTION_COUNT:
        raise AppError(
            f"This quiz must contain {QUIZ_QUESTION_COUNT} scored questions."
        )

    existing = await repository.list_progress(db, user.id)
    completed_before = _completed_ids(existing)
    _ensure_unlocked(item.track_id, completed_before)
    passed = data.score * 100 >= data.total * QUIZ_PASS_PERCENT

    await repository.record_quiz_attempt(
        db,
        user_id=user.id,
        item_id=item_id,
        score=data.score,
        total=data.total,
        passed=passed,
    )
    rows = await repository.list_progress(db, user.id)
    _promote_completed_tracks(user, _completed_ids(rows))
    await db.commit()
    _queue_certificate_emails(background_tasks, user, rows, completed_before)
    return _out(rows)
