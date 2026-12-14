"""Hub insight briefs: S3 keys and links, upload checks and who may do what.

The router is mounted on its own small app, so these tests do not need the
database or the optional GIS packages that main.py imports.
"""

import asyncio
import datetime
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.deps import get_current_user
from app.core.exceptions import AppError, app_error_handler
from app.db.session import get_db
from app.models.hub import Hub
from app.models.insight_brief import InsightBrief
from app.models.user import Role
from app.modules.insight_briefs import service
from app.modules.insight_briefs.router import router
from app.modules.insight_briefs.schemas import InsightBriefOut, InsightBriefPresign
from app.modules.media import s3

MB = 1024 * 1024
ADMIN = SimpleNamespace(id=30, role=Role.ADMIN, hub_id=None, is_active=True)
COORDINATOR = SimpleNamespace(id=40, role=Role.HUB_COORDINATOR, hub_id=2, is_active=True)


@pytest.fixture
def staging(monkeypatch):
    monkeypatch.setattr(s3.settings, "FOLDER", "staging")
    monkeypatch.setattr(s3.settings, "S3_BUCKET_NAME", "bucket")
    monkeypatch.setattr(s3.settings, "AWS_REGION", "eu-west-1")


# ---------------------------------------------------------------- S3 helpers


def test_brief_keys_are_readable_and_stay_in_the_hub_folder(staging):
    key = s3.build_insight_brief_key(2, "C:\\Users\\me\\2nd Quarter Activation Insight Brief  (1).pdf")
    assert key.startswith("staging/insight-briefs/2/")
    assert key.endswith("-2nd-quarter-activation-insight-brief-1.pdf")
    assert s3.validate_insight_brief_key(key) == key
    assert s3.validate_insight_brief_key(key, hub_id=2) == key
    with pytest.raises(ValueError):
        s3.validate_insight_brief_key(key, hub_id=4)
    for bad in (
        "staging/blog-files/2/0123456789abcdef-a.pdf",
        "staging/insight-briefs/../0123456789abcdef-a.pdf",
        "staging/insight-briefs/accra/0123456789abcdef-a.pdf",
        "staging/insight-briefs/2/a.pdf",
        "staging/insight-briefs/2/0123456789abcdef-a.exe",
        "prod/insight-briefs/2/0123456789abcdef-a.pdf",
    ):
        with pytest.raises(ValueError):
            s3.validate_insight_brief_key(bad)


def test_upload_policy_pins_pdf_type_and_30_mb_cap(monkeypatch, staging):
    captured = {}

    class Client:
        def generate_presigned_post(self, **kwargs):
            captured.update(kwargs)
            return {"url": "https://bucket.s3.amazonaws.com/", "fields": {"key": kwargs["Key"]}}

    monkeypatch.setattr(s3, "get_s3_client", Client)

    out = s3.generate_insight_brief_upload(4, "AIB 3 - Ng'ando walk.pdf")

    assert out.object_key.startswith("staging/insight-briefs/4/")
    assert {"Content-Type": "application/pdf"} in captured["Conditions"]
    assert ["content-length-range", 1, 30 * MB] in captured["Conditions"]


@pytest.mark.parametrize(("attachment", "disposition"), [(False, "inline"), (True, "attachment")])
def test_download_link_names_the_file_after_the_title(monkeypatch, staging, attachment, disposition):
    captured = {}

    class Client:
        def generate_presigned_url(self, op, Params, ExpiresIn):
            captured.update(Params)
            return "https://signed"

    monkeypatch.setattr(s3, "get_s3_client", Client)
    key = s3.build_insight_brief_key(4, "brief.pdf")

    assert s3.generate_insight_brief_download(key, 'Activation 3: Ng\'ando "Walk"', attachment=attachment) == "https://signed"
    assert captured["ResponseContentDisposition"] == f"{disposition}; filename=\"Activation 3 Ng'ando Walk.pdf\""
    assert captured["ResponseContentType"] == "application/pdf"


def test_inspect_reads_the_size_from_the_range_reply(monkeypatch, staging):
    class Body:
        def read(self, n):
            return b"%PDF-1.7"[:n]

    class Client:
        def get_object(self, **kwargs):
            assert kwargs["Range"] == "bytes=0-4"
            return {"Body": Body(), "ContentRange": "bytes 0-4/284312", "ContentLength": 5}

    monkeypatch.setattr(s3, "get_s3_client", Client)
    key = s3.build_insight_brief_key(1, "brief.pdf")

    assert s3.inspect_insight_brief(key) == (284312, b"%PDF-")


def test_inspect_returns_none_when_nothing_was_uploaded(monkeypatch, staging):
    class Client:
        def get_object(self, **kwargs):
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")

    monkeypatch.setattr(s3, "get_s3_client", Client)

    assert s3.inspect_insight_brief(s3.build_insight_brief_key(1, "brief.pdf")) is None


def test_presign_accepts_only_pdfs_up_to_30_mb():
    InsightBriefPresign(hub_id=2, file_name="brief.pdf", content_type="application/pdf", size_bytes=30 * MB)
    with pytest.raises(ValidationError):
        InsightBriefPresign(hub_id=2, file_name="a.png", content_type="image/png", size_bytes=10)
    with pytest.raises(ValidationError):
        InsightBriefPresign(hub_id=2, file_name="a.pdf", content_type="application/pdf", size_bytes=30 * MB + 1)


# ---------------------------------------------------------------- saving a brief


class FakeDb:
    def __init__(self):
        self.hub = Hub(id=2, hub_name="Accra Cityzens Hub", hub_city="Accra")
        self.added = []
        self.commits = 0

    async def get(self, model, key):
        return self.hub if model is Hub and key == 2 else None

    def add(self, row):
        self.added.append(row)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        pass

    async def refresh(self, row):
        row.id = 1
        row.created_at = datetime.datetime(2026, 12, 14, tzinfo=datetime.UTC)


def _create(db, key):
    data = service.InsightBriefCreate(hub_id=2, title="1st Quarter Brief", object_key=key, file_name="q1.pdf")
    return asyncio.run(service.create_brief(db, data, ADMIN))


def test_create_saves_the_size_s3_reports(monkeypatch, staging):
    key = s3.build_insight_brief_key(2, "q1.pdf")
    monkeypatch.setattr(s3, "inspect_insight_brief", lambda k: (196517, b"%PDF-"))
    db = FakeDb()

    out = _create(db, key)

    assert out.hub_name == "Accra" and out.file_size == 196517
    (row,) = db.added
    assert isinstance(row, InsightBrief)
    assert (row.file_key, row.uploaded_by_id, db.commits) == (key, ADMIN.id, 1)


def test_create_rejects_and_removes_a_file_that_is_not_a_pdf(monkeypatch, staging):
    key = s3.build_insight_brief_key(2, "q1.pdf")
    deleted = []
    monkeypatch.setattr(s3, "inspect_insight_brief", lambda k: (100, b"<html"))
    monkeypatch.setattr(s3, "delete_insight_brief", deleted.append)
    db = FakeDb()

    with pytest.raises(service.InvalidBriefError):
        _create(db, key)

    assert deleted == [key] and db.added == []


def test_create_rejects_a_key_from_another_hub(staging):
    with pytest.raises(service.InvalidBriefError):
        _create(FakeDb(), s3.build_insight_brief_key(4, "q1.pdf"))


def test_create_asks_for_a_new_upload_when_the_object_is_missing(monkeypatch, staging):
    monkeypatch.setattr(s3, "inspect_insight_brief", lambda k: None)
    with pytest.raises(service.InvalidBriefError):
        _create(FakeDb(), s3.build_insight_brief_key(2, "q1.pdf"))


# ---------------------------------------------------------------- endpoints


BRIEF = InsightBriefOut(
    id=1,
    hub_id=2,
    hub_name="Accra",
    title="1st Quarter Brief",
    file_name="q1.pdf",
    file_size=196517,
    created_at=datetime.datetime(2026, 12, 14, tzinfo=datetime.UTC),
)


@pytest.fixture
def make_client(monkeypatch):
    calls = {}

    async def list_briefs(db, *, hub_id=None, hub_slug=None):
        calls["list"] = (hub_id, hub_slug)
        return [BRIEF]

    async def file_url(db, brief_id, *, download):
        calls["file"] = (brief_id, download)
        return "https://signed.example/brief.pdf"

    async def presign(db, data):
        calls["presign"] = data.hub_id
        return s3.PresignUploadResponse(
            upload_url="https://bucket/", upload_fields={}, object_key="k", file_url="u", expires_in=900
        )

    monkeypatch.setattr(service, "list_briefs", list_briefs)
    monkeypatch.setattr(service, "file_url", file_url)
    monkeypatch.setattr(service, "presign", presign)

    def build(user):
        app = FastAPI()
        app.include_router(router)
        app.add_exception_handler(AppError, app_error_handler)

        async def no_db():
            yield None

        app.dependency_overrides[get_db] = no_db
        app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app), calls

    return build


def test_anyone_can_list_a_hubs_briefs(make_client):
    client, calls = make_client(None)

    response = client.get("/insight-briefs", params={"hub": "accra"})

    assert response.status_code == 200
    assert response.json()[0]["title"] == "1st Quarter Brief"
    assert calls["list"] == (None, "accra")


@pytest.mark.parametrize(("query", "download"), [("", False), ("?download=true", True)])
def test_file_link_redirects_to_the_signed_pdf(make_client, query, download):
    client, calls = make_client(None)

    response = client.get(f"/insight-briefs/1/file{query}", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == "https://signed.example/brief.pdf"
    assert calls["file"] == (1, download)


def test_only_admins_can_upload(make_client):
    body = {"hub_id": 2, "file_name": "q1.pdf", "content_type": "application/pdf", "size_bytes": 1000}

    client, _ = make_client(COORDINATOR)
    assert client.post("/insight-briefs/presign", json=body).status_code == 403

    client, calls = make_client(ADMIN)
    assert client.post("/insight-briefs/presign", json=body).status_code == 200
    assert calls["presign"] == 2
