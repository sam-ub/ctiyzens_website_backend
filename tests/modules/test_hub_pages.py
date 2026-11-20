import datetime
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.deps import get_current_user
from app.core.exceptions import ConflictError, PermissionDeniedError
from app.db.session import get_db
from app.models.user import Role
from app.modules.hubs import pages
from app.modules.hubs.schemas import HubPageContent, HubPageWrite

NOW = datetime.datetime(2026, 11, 19, 10, tzinfo=datetime.UTC)
ADDIS_JSON = Path(__file__).parents[2] / "scripts" / "hub_pages" / "addis-ababa.json"


def _user(role: Role, user_id: int = 7, hub_id: int | None = 16, **extra):
    return SimpleNamespace(
        id=user_id,
        role=role,
        hub_id=hub_id,
        first_name=extra.get("first_name", "Miheret"),
        last_name=extra.get("last_name", "Tadesse"),
        short_bio=extra.get("short_bio"),
        profile_photo_url=extra.get("profile_photo_url"),
        is_active=True,
    )


COORDINATOR = _user(Role.HUB_COORDINATOR)
OTHER_COORDINATOR = _user(Role.HUB_COORDINATOR, user_id=8, hub_id=3)
SUPERVISOR = _user(Role.HUB_SUPERVISOR, user_id=9, hub_id=None)
RUN_LEADER = _user(Role.RUN_LEADER, user_id=10)

HUB = SimpleNamespace(
    id=16,
    hub_name="Addis Ababa Cityzens Hub",
    hub_city="Addis Ababa",
    country="Ethiopia",
    hub_address=None,
    hosting_organisation="The Urban Center",
    hosting_organisation_url=None,
)


class FakeDb:
    def __init__(self, page=None, fail_commit: Exception | None = None):
        self.page = page
        self.fail_commit = fail_commit
        self.commits = 0

    async def get(self, model, key):
        if model.__name__ == "Hub":
            return HUB if key == HUB.id else None
        return self.page if key == HUB.id else None

    def add(self, row):
        self.page = row

    async def commit(self):
        if self.fail_commit:
            raise self.fail_commit
        self.commits += 1

    async def rollback(self):
        pass

    async def refresh(self, row):
        row.updated_at = NOW


# ---------------------------------------------------------------- content rules


def test_addis_seed_file_is_valid_content():
    content = HubPageContent.model_validate(json.loads(ADDIS_JSON.read_text(encoding="utf-8")))
    assert content.tagline == "For a better urbanity in Ethiopia."
    assert len(content.activities) == 4
    assert len(content.highlights) == 4


@pytest.mark.parametrize(
    "url",
    ["javascript:alert(1)", "http://insecure.example", "//evil.example/x.jpg", "data:image/png;base64,xx", "https://a b"],
)
def test_unsafe_image_urls_are_refused(url):
    with pytest.raises(ValidationError):
        HubPageContent.model_validate({"hero_images": [url]})


def test_site_paths_are_fine_for_images_but_not_for_links():
    content = HubPageContent.model_validate({"location_image": "/hubs/addis-ababa/x.jpg"})
    assert content.location_image == "/hubs/addis-ababa/x.jpg"
    with pytest.raises(ValidationError):
        HubPageContent.model_validate({"socials": [{"label": "Site", "url": "/hubs"}]})


def test_blank_optional_urls_become_none():
    content = HubPageContent.model_validate({"video_url": "  ", "map_url": ""})
    assert content.video_url is None and content.map_url is None


def test_sdgs_are_1_to_17_sorted_and_unique():
    assert HubPageContent.model_validate({"sdgs": [11, 3, 11]}).sdgs == [3, 11]
    with pytest.raises(ValidationError):
        HubPageContent.model_validate({"sdgs": [18]})


def test_unknown_fields_and_overlong_lists_are_refused():
    with pytest.raises(ValidationError):
        HubPageContent.model_validate({"air_quality": "good"})
    with pytest.raises(ValidationError):
        HubPageContent.model_validate({"hero_images": ["/a.jpg"] * 4})


def test_stored_content_that_no_longer_validates_still_loads():
    content = pages._content({"tagline": "Hello", "sdgs": [99], "retired_field": 1})
    assert content.tagline == "Hello"
    assert content.sdgs == []


# ---------------------------------------------------------------- people and slugs


def test_slug_matches_the_websites_hub_ids():
    assert pages.slugify("Addis Ababa") == "addis-ababa"
    assert pages.slugify("Bogotá ") == "bogota"
    assert pages.slugify(None) == ""


def test_coordinators_get_full_names_run_leaders_an_initial():
    coordinator = pages.person_out(COORDINATOR, full_name=True)
    leader = pages.person_out(_user(Role.RUN_LEADER, first_name="Abel", last_name="Bekele"), full_name=False)
    assert coordinator.name == "Miheret Tadesse"
    assert coordinator.role == "Hub coordinator"
    assert leader.name == "Abel B."
    assert leader.initials == "AB"
    assert leader.role == "Run leader"


def test_long_bios_are_shortened_on_a_word():
    person = pages.person_out(_user(Role.RUN_LEADER, short_bio="word " * 200), full_name=False)
    assert len(person.bio) <= pages.BIO_LIMIT
    assert person.bio.endswith("…")


def test_who_can_edit_a_hub_page():
    assert pages.can_edit(COORDINATOR, 16)
    assert not pages.can_edit(OTHER_COORDINATOR, 16)
    assert pages.can_edit(SUPERVISOR, 16)
    assert not pages.can_edit(RUN_LEADER, 16)


# ---------------------------------------------------------------- saving


def _write(**extra) -> HubPageWrite:
    return HubPageWrite.model_validate({"content": {"tagline": "Hi"}, **extra})


async def test_first_save_creates_the_page_with_the_city_slug():
    db = FakeDb()
    out = await pages.save_page(db, 16, _write(is_published=True), COORDINATOR)
    assert out.slug == "addis-ababa"
    assert out.is_published and out.exists
    assert db.page.updated_by_id == COORDINATOR.id
    assert db.page.content["tagline"] == "Hi"
    assert not out.can_change_slug


async def test_coordinators_cannot_change_the_slug_supervisors_can():
    db = FakeDb()
    out = await pages.save_page(db, 16, _write(slug="somewhere-else"), COORDINATOR)
    assert out.slug == "addis-ababa"
    out = await pages.save_page(db, 16, _write(slug="addis"), SUPERVISOR)
    assert out.slug == "addis"


async def test_coordinators_of_another_hub_cannot_save():
    with pytest.raises(PermissionDeniedError):
        await pages.save_page(FakeDb(), 16, _write(), OTHER_COORDINATOR)
    with pytest.raises(PermissionDeniedError):
        await pages.get_editable_page(FakeDb(), 16, RUN_LEADER)


async def test_a_taken_slug_is_a_conflict():
    from sqlalchemy.exc import IntegrityError

    db = FakeDb(fail_commit=IntegrityError("insert", {}, Exception("duplicate")))
    with pytest.raises(ConflictError):
        await pages.save_page(db, 16, _write(slug="lagos"), SUPERVISOR)


async def test_editor_gets_a_blank_page_before_the_first_save():
    out = await pages.get_editable_page(FakeDb(), 16, COORDINATOR)
    assert not out.exists and not out.is_published
    assert out.slug == "addis-ababa"
    assert out.content.highlights == []


# ---------------------------------------------------------------- routing


@pytest.fixture
def client():
    import main

    async def no_db():
        yield None

    main.app.dependency_overrides[get_db] = no_db
    main.app.dependency_overrides[get_current_user] = lambda: COORDINATOR
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_routes_resolve_to_the_right_handlers(client, monkeypatch):
    seen = []

    async def public(_db, slug):
        seen.append(("public", slug))
        raise pages.NotFoundError("none")

    async def editable(_db, hub_id, user):
        seen.append(("edit", hub_id, user.id))
        raise PermissionDeniedError("no")

    monkeypatch.setattr(pages, "get_public_page", public)
    monkeypatch.setattr(pages, "get_editable_page", editable)

    assert client.get("/hubs/pages/addis-ababa").status_code == 404
    assert client.get("/hubs/16/page").status_code == 403
    assert client.put("/hubs/16/page", json={"content": {"nope": 1}}).status_code == 422
    assert seen == [("public", "addis-ababa"), ("edit", 16, COORDINATOR.id)]


def test_hub_image_upload_is_refused_for_another_hub(client):
    response = client.post(
        "/media/hub-images",
        data={"hub_id": "3", "kind": "photo"},
        files={"file": ("a.jpg", b"x", "image/jpeg")},
    )
    assert response.status_code == 403


def test_addis_migration_ships_the_same_valid_content_as_the_seed_file():
    import importlib.util

    path = Path(__file__).parents[2] / "alembic" / "versions" / "f7a8b9c0d1e2_seed_addis_ababa_hub_page.py"
    spec = importlib.util.spec_from_file_location("seed_addis_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    assert migration.down_revision == "e6f7a8b9c0d1"
    assert migration.SLUG == pages.slugify("Addis Ababa")
    assert migration.CONTENT == json.loads(ADDIS_JSON.read_text(encoding="utf-8"))
    HubPageContent.model_validate(migration.CONTENT)
