import datetime
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.models.user import Role
from app.modules.feedback import service
from app.modules.feedback.schemas import FeedbackCreate
from app.modules.media import s3
from app.modules.media.schemas import FeedbackImageUploadRequest


def test_feedback_requires_title_and_description() -> None:
    assert FeedbackCreate(
        title="Dashboard idea",
        description="Please add a weekly view.",
    ).picture_url is None

    with pytest.raises(ValidationError):
        FeedbackCreate(title=" ", description="Useful detail")
    with pytest.raises(ValidationError):
        FeedbackCreate(title="Useful title", description=" ")


def test_feedback_image_key_is_scoped(monkeypatch) -> None:
    monkeypatch.setattr(s3.settings, "FOLDER", "staging")
    upload = FeedbackImageUploadRequest(
        file_name="Screen Shot.PNG",
        content_type="image/png",
        size_bytes=1024,
        title="Dashboard idea",
    )

    key = s3.build_feedback_image_key(upload)

    assert key.startswith("staging/feedback/dashboard-idea/")
    assert re.search(r"/[0-9a-f]{32}-screen-shot\.png$", key)
    assert s3.validate_feedback_image_key(key) == key


@pytest.mark.asyncio
async def test_submission_notifies_admins_in_app_without_email(monkeypatch) -> None:
    db = SimpleNamespace(
        add=lambda _feedback: None,
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    now = datetime.datetime.now(datetime.UTC)

    async def refresh(feedback):
        feedback.id = 9
        feedback.created_at = now

    db.refresh.side_effect = refresh
    user = SimpleNamespace(
        id=4,
        first_name="Ada",
        last_name="Lovelace",
        email="ada@example.com",
    )
    admins = [SimpleNamespace(id=1)]
    users_with_roles = AsyncMock(return_value=admins)
    deliver = AsyncMock()
    monkeypatch.setattr(
        service.notification_service,
        "users_with_roles",
        users_with_roles,
    )
    monkeypatch.setattr(service.notification_service, "deliver", deliver)

    result = await service.create_feedback(
        db,
        FeedbackCreate(title="Dashboard idea", description="A weekly view."),
        user,
        SimpleNamespace(),
    )

    assert result.user_email == "ada@example.com"
    users_with_roles.assert_awaited_once_with(db, {Role.ADMIN})
    assert deliver.await_args.kwargs["queue_email"] is False
    assert deliver.await_args.kwargs["href"] == "/dashboard/feedback"
