"""Lived Experience contracts, publication boundaries, and media safety."""

import asyncio
import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.modules.media.s3 import (
    _matches_image_signature,
    build_story_image_key,
    validate_story_image_key,
)
from app.modules.media.schemas import StoryImageUploadRequest
from app.modules.media.schemas import StoryImageUploadResponse
from app.modules.media import s3
from app.modules.stories.schemas import StoryCreate
from app.modules.stories import repository
from app.modules.stories import service
from app.db.session import get_db
from app.core.deps import get_current_user
from app.models.user import User
from main import app


def story_payload(**changes):
    return {
        "title": "A walk through Ogudu",
        "body": "We noticed shade, busy crossings and a quiet side street.",
        "photo_consent_confirmed": True,
        "photos": [{"object_key": "staging/stories/user-7/image.jpg", "alt_text": "People on a street"}],
        **changes,
    }


def test_story_requires_photo_consent_and_unique_photos():
    StoryCreate.model_validate(story_payload())
    with pytest.raises(ValidationError):
        StoryCreate.model_validate(story_payload(photo_consent_confirmed=False))
    with pytest.raises(ValidationError):
        StoryCreate.model_validate(story_payload(photos=[]))
    with pytest.raises(ValidationError):
        StoryCreate.model_validate(story_payload(photos=story_payload()["photos"] * 2))


def test_uploaded_story_image_key_is_scoped_to_author():
    upload = StoryImageUploadRequest(
        file_name="evening walk.png",
        content_type="image/png",
        size_bytes=100,
        author_id=7,
    )
    key = build_story_image_key(upload)
    assert validate_story_image_key(key, author_id=7) == key
    with pytest.raises(ValueError):
        validate_story_image_key(key, author_id=8)
    with pytest.raises(ValueError):
        validate_story_image_key("staging/stories/user-7/../user-8/photo.png", author_id=7)


def test_story_image_signature_check_rejects_mismatched_payload():
    assert _matches_image_signature(b"\x89PNG\r\n\x1a\n" + b"a" * 20, "image/png")
    assert not _matches_image_signature(b"not really an image", "image/png")


def test_public_story_queries_only_select_published_status():
    statements = []

    async def execute(statement):
        statements.append(statement)
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))

    asyncio.run(repository.list_published(SimpleNamespace(execute=execute), limit=12, offset=0))
    assert "lived_experience_stories.status =" in str(statements[0])
    assert statements[0].compile().params["status_1"] == "published"


def test_public_gallery_does_not_require_login(monkeypatch):
    async def fake_db():
        yield None

    async def no_published_stories(_db, *, limit, offset):
        assert limit == 12 and offset == 0
        return []

    monkeypatch.setattr(repository, "list_published", no_published_stories)
    app.dependency_overrides[get_db] = fake_db
    try:
        response = TestClient(app).get("/stories")
        assert response.status_code == 200
        assert response.json() == []
    finally:
        app.dependency_overrides.clear()


def test_submission_requires_login():
    async def fake_db():
        yield None

    app.dependency_overrides[get_db] = fake_db
    try:
        client = TestClient(app)
        assert client.get("/stories/mine").status_code == 401
        assert client.post("/stories", json=story_payload()).status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_new_story_is_published_immediately(monkeypatch):
    image_key = build_story_image_key(
        StoryImageUploadRequest(
            file_name="walk.jpg", content_type="image/jpeg", size_bytes=100, author_id=7
        )
    )
    data = StoryCreate.model_validate(
        story_payload(photos=[{"object_key": image_key, "alt_text": "People walking"}])
    )
    author = User(id=7, first_name="Ada", last_name="Okafor")
    saved = []

    class FakeDb:
        def add(self, story):
            saved.append(story)

        async def commit(self):
            saved[0].id = 42

        async def rollback(self):
            raise AssertionError("A valid story should not roll back")

    async def get_by_id(_db, story_id):
        assert story_id == 42
        return saved[0]

    monkeypatch.setattr(repository, "get_by_id", get_by_id)
    story = asyncio.run(service.create_story(FakeDb(), data, author))
    assert story.status == "published"
    assert story.published_at is not None


def test_no_review_routes_are_exposed():
    paths = {route.path for route in app.routes if hasattr(route, "path")}
    assert "/stories/pending" not in paths
    assert "/stories/{story_id}/decision" not in paths


def test_upload_publish_and_anonymous_read_flow(monkeypatch):
    """Exercise HTTP wiring without a real S3 bucket or database write."""
    author = User(id=7, first_name="Ada", last_name="Okafor")
    saved = []

    class FakeDb:
        def add(self, story):
            story.id = 42
            story.created_at = datetime.datetime.now(datetime.UTC)
            for index, photo in enumerate(story.photos, start=1):
                photo.id = index
            saved.append(story)

        async def commit(self):
            pass

        async def rollback(self):
            raise AssertionError("A valid submission should not roll back")

    async def fake_db():
        yield FakeDb()

    async def fake_user():
        return author

    def fake_upload(data, content):
        assert data.author_id == author.id
        assert content.startswith(b"\x89PNG\r\n\x1a\n")
        return StoryImageUploadResponse(
            object_key=build_story_image_key(data), file_url="unused"
        )

    async def get_by_id(_db, story_id):
        assert story_id == 42
        return saved[0]

    async def list_published(_db, *, limit, offset):
        assert limit == 12 and offset == 0
        return saved

    async def get_published(_db, slug):
        return saved[0] if saved and slug == saved[0].slug else None

    monkeypatch.setattr(s3, "store_story_image", fake_upload)
    monkeypatch.setattr(repository, "get_by_id", get_by_id)
    monkeypatch.setattr(repository, "list_published", list_published)
    monkeypatch.setattr(repository, "get_published", get_published)
    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_current_user] = fake_user
    try:
        client = TestClient(app)
        upload = client.post(
            "/media/story-images",
            files={"file": ("walk.png", b"\x89PNG\r\n\x1a\n" + b"photo", "image/png")},
        )
        assert upload.status_code == 200
        object_key = upload.json()["object_key"]
        assert upload.json()["file_url"].endswith(object_key)

        created = client.post(
            "/stories",
            json=story_payload(
                photos=[{"object_key": object_key, "alt_text": "People walking"}]
            ),
        )
        assert created.status_code == 201
        story = created.json()
        assert story["status"] == "published"
        assert story["published_at"]
        assert story["photos"][0]["url"].endswith(object_key)

        del app.dependency_overrides[get_current_user]
        listing = client.get("/stories")
        detail = client.get(f"/stories/{story['slug']}")
        assert listing.status_code == 200
        assert listing.json()[0]["slug"] == story["slug"]
        assert detail.status_code == 200
        assert detail.json()["title"] == story["title"]
    finally:
        app.dependency_overrides.clear()
