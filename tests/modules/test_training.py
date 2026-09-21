import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import BackgroundTasks
from pydantic import ValidationError

from app.core.exceptions import AppError, NotFoundError, PermissionDeniedError
from app.modules.training import service
from app.modules.training.curriculum import ITEMS_BY_ID, TRACK_ITEM_IDS
from app.modules.training.schemas import QuizAttemptCreate


def _user(**overrides):
    defaults = {
        "id": 7,
        "first_name": "Amara",
        "last_name": "Okonkwo",
        "email": "amara@example.org",
        "run_tracker": False,
        "run_leader": False,
    }
    return SimpleNamespace(**{**defaults, **overrides})


def _row(
    item_id: str,
    *,
    completed: bool = True,
    kind: str | None = None,
):
    return SimpleNamespace(
        item_id=item_id,
        item_kind=kind or ITEMS_BY_ID[item_id].kind,
        score=5 if kind == "quiz" else None,
        total=5 if kind == "quiz" else None,
        passed=True if kind == "quiz" else None,
        completed_at=datetime.datetime.now(datetime.UTC) if completed else None,
    )


def test_curriculum_matches_portal_item_counts() -> None:
    assert len(TRACK_ITEM_IDS["run-tracker"]) == 28
    assert len(TRACK_ITEM_IDS["run-leader"]) == 109
    assert len(ITEMS_BY_ID) == 137


def test_quiz_attempt_validates_score() -> None:
    with pytest.raises(ValidationError):
        QuizAttemptCreate(score=6, total=5)


@pytest.mark.asyncio
async def test_completing_tracker_promotes_user(monkeypatch) -> None:
    item_id = "tracker-01-01"
    before = [
        _row(candidate)
        for candidate in TRACK_ITEM_IDS["run-tracker"]
        if candidate != item_id
    ]
    after = before + [_row(item_id)]
    monkeypatch.setattr(
        service.repository,
        "list_progress",
        AsyncMock(side_effect=[before, after]),
    )
    complete = AsyncMock()
    monkeypatch.setattr(service.repository, "complete_lesson", complete)
    db = SimpleNamespace(commit=AsyncMock())
    user = SimpleNamespace(id=7, run_tracker=False, run_leader=False)

    result = await service.complete_lesson(db, user, item_id)

    assert user.run_tracker is True
    assert len(result.completed_item_ids) == 28
    complete.assert_awaited_once_with(db, user_id=7, item_id=item_id)
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_leader_items_require_tracker_completion(monkeypatch) -> None:
    monkeypatch.setattr(
        service.repository,
        "list_progress",
        AsyncMock(return_value=[]),
    )
    db = SimpleNamespace(commit=AsyncMock())
    user = SimpleNamespace(id=7, run_tracker=False, run_leader=False)

    with pytest.raises(PermissionDeniedError):
        await service.complete_lesson(db, user, "leader-01-01")


@pytest.mark.asyncio
async def test_leader_items_ignore_tracker_flag_until_track_is_done(monkeypatch) -> None:
    monkeypatch.setattr(
        service.repository,
        "list_progress",
        AsyncMock(return_value=[]),
    )
    db = SimpleNamespace(commit=AsyncMock())
    user = SimpleNamespace(id=7, run_tracker=True, run_leader=False)

    with pytest.raises(PermissionDeniedError):
        await service.complete_lesson(db, user, "leader-01-01")


@pytest.mark.asyncio
async def test_quiz_pass_is_calculated_server_side(monkeypatch) -> None:
    quiz_id = "tracker-02-08"
    before = [_row(item_id) for item_id in TRACK_ITEM_IDS["run-tracker"] if item_id != quiz_id]
    after = before + [_row(quiz_id, kind="quiz")]
    monkeypatch.setattr(
        service.repository,
        "list_progress",
        AsyncMock(side_effect=[before, after]),
    )
    record = AsyncMock()
    monkeypatch.setattr(service.repository, "record_quiz_attempt", record)
    db = SimpleNamespace(commit=AsyncMock())
    user = SimpleNamespace(id=7, run_tracker=False, run_leader=False)

    await service.record_quiz_attempt(
        db,
        user,
        quiz_id,
        QuizAttemptCreate(score=4, total=5),
    )

    assert record.await_args.kwargs["passed"] is True
    assert user.run_tracker is True


@pytest.mark.asyncio
async def test_quiz_rejects_unexpected_question_count() -> None:
    db = SimpleNamespace(commit=AsyncMock())
    user = SimpleNamespace(id=7, run_tracker=False, run_leader=False)

    with pytest.raises(AppError):
        await service.record_quiz_attempt(
            db,
            user,
            "tracker-02-08",
            QuizAttemptCreate(score=8, total=10),
        )


@pytest.mark.asyncio
async def test_certificate_needs_a_finished_track(monkeypatch) -> None:
    rows = [_row(item_id) for item_id in list(TRACK_ITEM_IDS["run-tracker"])[:-1]]
    monkeypatch.setattr(
        service.repository,
        "list_progress",
        AsyncMock(return_value=rows),
    )

    with pytest.raises(PermissionDeniedError):
        await service.build_certificate(SimpleNamespace(), _user(), "run-tracker")


@pytest.mark.asyncio
async def test_certificate_is_a_pdf_named_after_the_recipient(monkeypatch) -> None:
    rows = [_row(item_id) for item_id in TRACK_ITEM_IDS["run-tracker"]]
    monkeypatch.setattr(
        service.repository,
        "list_progress",
        AsyncMock(return_value=rows),
    )

    pdf, filename = await service.build_certificate(
        SimpleNamespace(),
        _user(),
        "run-tracker",
    )

    assert pdf.startswith(b"%PDF")
    assert filename == "amara-okonkwo-run-tracker-certificate.pdf"


@pytest.mark.asyncio
async def test_unknown_track_has_no_certificate() -> None:
    with pytest.raises(NotFoundError):
        await service.build_certificate(SimpleNamespace(), _user(), "run-mayor")


@pytest.mark.asyncio
async def test_certificate_email_is_queued_once_on_completion(monkeypatch) -> None:
    item_id = "tracker-01-01"
    before = [
        _row(candidate)
        for candidate in TRACK_ITEM_IDS["run-tracker"]
        if candidate != item_id
    ]
    after = before + [_row(item_id)]
    monkeypatch.setattr(
        service.repository,
        "list_progress",
        AsyncMock(side_effect=[before, after, after, after]),
    )
    monkeypatch.setattr(service.repository, "complete_lesson", AsyncMock())
    db = SimpleNamespace(commit=AsyncMock())
    user = _user()
    background_tasks = BackgroundTasks()

    await service.complete_lesson(db, user, item_id, background_tasks)
    assert len(background_tasks.tasks) == 1
    queued = background_tasks.tasks[0]
    assert queued.args[0] == user.email
    assert queued.args[2] == "Run Tracker"
    assert queued.args[4].startswith(b"%PDF")

    # Re-completing an item on an already finished track must not mail again.
    await service.complete_lesson(db, user, item_id, background_tasks)
    assert len(background_tasks.tasks) == 1
