import datetime
from types import SimpleNamespace

import pytest

from app.core.exceptions import PermissionDeniedError
from app.models.story import StorySlot
from app.models.user import Role
from app.modules.runs import story
from app.modules.runs.schemas import StoryPhotoUpdate


def _photo(photo_id: int, slot: str, caption: str | None = None):
    return SimpleNamespace(
        id=photo_id,
        run_id=7,
        slot=slot,
        caption=caption,
        image_url=f"https://api.example.org/media/run-images/staging/runs/x/story/{photo_id}.jpg",
        object_key=f"staging/runs/x/story/{photo_id}.jpg",
        created_at=datetime.datetime(2026, 11, 1, 8, photo_id, tzinfo=datetime.UTC),
    )


def _user(role: Role, hub_id: int | None = 3, user_id: int = 11):
    return SimpleNamespace(id=user_id, role=role, hub_id=hub_id)


RUN = SimpleNamespace(
    id=7,
    hub_ref_id=3,
    run_name="Kamukunji Run",
    run_description="Youth run through the market.",
    date=datetime.date(2026, 11, 1),
    starting_time=datetime.time(7, 30),
    starting_address="Kamukunji Grounds",
    city="Nairobi",
    country="Kenya",
    run_distance=4.2,
    hub=SimpleNamespace(hub_name="Nairobi Hub"),
    project=None,
)
STORY_RUN = story.story_run_out(RUN, participant_count=23)


def test_story_run_summary_carries_the_opening_slide_details():
    assert STORY_RUN.name == "Kamukunji Run"
    assert STORY_RUN.hub_name == "Nairobi Hub"
    assert STORY_RUN.project_name is None
    assert STORY_RUN.participant_count == 23
    assert STORY_RUN.distance_km == 4.2


def test_story_is_ready_with_both_group_photos_and_a_gps_track():
    photos = [_photo(1, "start_group"), _photo(2, "process", "Fitting sensors"), _photo(3, "end_group")]
    out = story.story_out(STORY_RUN, photos, has_gps_track=True)
    assert out.ready is True
    assert out.missing_slots == []
    assert [p.slot for p in out.photos] == ["start_group", "process", "end_group"]


def test_story_names_the_missing_compulsory_photos():
    out = story.story_out(STORY_RUN, [_photo(2, "process", "Briefing")], has_gps_track=True)
    assert out.ready is False
    assert out.missing_slots == ["start_group", "end_group"]


def test_story_is_not_ready_without_a_gps_track():
    out = story.story_out(STORY_RUN, [_photo(1, "start_group"), _photo(3, "end_group")], has_gps_track=False)
    assert out.missing_slots == []
    assert out.ready is False


def test_process_photos_need_a_caption_but_group_photos_do_not():
    assert story.clean_caption(StorySlot.START_GROUP, "  ") is None
    assert story.clean_caption(StorySlot.PROCESS, "  Briefing the team ") == "Briefing the team"
    with pytest.raises(story.StoryValidationError):
        story.clean_caption(StorySlot.PROCESS, "   ")
    with pytest.raises(story.StoryValidationError):
        story.clean_caption(StorySlot.END_GROUP, "x" * 501)


def test_only_the_runs_hub_coordinator_and_senior_staff_edit_the_story():
    assert story.can_edit_story(_user(Role.HUB_COORDINATOR, hub_id=3), RUN)
    assert not story.can_edit_story(_user(Role.HUB_COORDINATOR, hub_id=4), RUN)
    assert story.can_edit_story(_user(Role.HUB_SUPERVISOR, hub_id=None), RUN)
    assert story.can_edit_story(_user(Role.ADMIN, hub_id=None), RUN)
    assert not story.can_edit_story(_user(Role.RUN_LEADER, hub_id=3), RUN)


class FakeDb:
    def __init__(self):
        self.added = []
        self.deleted = []
        self.commits = 0

    def add(self, row):
        row.id = 99
        row.created_at = datetime.datetime(2026, 11, 1, 9, tzinfo=datetime.UTC)
        self.added.append(row)

    async def delete(self, row):
        self.deleted.append(row)

    async def commit(self):
        self.commits += 1


@pytest.fixture
def fake_repo(monkeypatch):
    rows: list = []

    async def get_run(_db, run_id):
        return RUN if run_id == RUN.id else None

    async def booking_metadata(_db, run_ids, runner_id=None):
        return {run_id: 23 for run_id in run_ids}, set()

    async def list_story_photos(_db, _run_id):
        return list(rows)

    async def get_story_photo(_db, run_id, photo_id):
        return next((r for r in rows if r.id == photo_id and r.run_id == run_id), None)

    async def has_gps_track(_db, _run_id):
        return True

    monkeypatch.setattr(story.repository, "get_run", get_run)
    monkeypatch.setattr(story.repository, "get_run_for_brief", get_run)
    monkeypatch.setattr(story.repository, "booking_metadata", booking_metadata)
    monkeypatch.setattr(story.repository, "list_story_photos", list_story_photos)
    monkeypatch.setattr(story.repository, "get_story_photo", get_story_photo)
    monkeypatch.setattr(story.repository, "has_gps_track", has_gps_track)
    return rows


@pytest.mark.asyncio
async def test_coordinator_upload_stores_the_photo_and_returns_the_story(monkeypatch, fake_repo):
    stored = {}

    def store(run_name, content):
        stored["run_name"] = run_name
        stored["content"] = content
        return "staging/runs/kamukunji-run/story/abc.jpg"

    monkeypatch.setattr(story.s3, "store_run_story_image", store)
    db = FakeDb()

    out = await story.add_story_photo(
        db,
        7,
        _user(Role.HUB_COORDINATOR),
        slot=StorySlot.START_GROUP,
        caption="  ",
        content=b"jpeg-bytes",
        stable_url_for=lambda key: f"https://api.example.org/media/run-images/{key}",
    )

    assert stored == {"run_name": "Kamukunji Run", "content": b"jpeg-bytes"}
    row = db.added[0]
    assert row.slot == "start_group"
    assert row.caption is None
    assert row.uploaded_by_id == 11
    assert row.image_url.endswith("/media/run-images/staging/runs/kamukunji-run/story/abc.jpg")
    assert db.commits == 1
    assert out.run_id == 7
    assert out.run.participant_count == 23


@pytest.mark.asyncio
async def test_run_leader_cannot_upload_story_photos(monkeypatch, fake_repo):
    monkeypatch.setattr(story.s3, "store_run_story_image", lambda *_: pytest.fail("stored"))
    with pytest.raises(PermissionDeniedError):
        await story.add_story_photo(
            FakeDb(),
            7,
            _user(Role.RUN_LEADER),
            slot=StorySlot.END_GROUP,
            caption=None,
            content=b"x",
            stable_url_for=str,
        )


@pytest.mark.asyncio
async def test_process_upload_without_caption_is_rejected_before_storing(monkeypatch, fake_repo):
    monkeypatch.setattr(story.s3, "store_run_story_image", lambda *_: pytest.fail("stored"))
    with pytest.raises(story.StoryValidationError):
        await story.add_story_photo(
            FakeDb(),
            7,
            _user(Role.ADMIN, hub_id=None),
            slot=StorySlot.PROCESS,
            caption=None,
            content=b"x",
            stable_url_for=str,
        )


@pytest.mark.asyncio
async def test_delete_removes_the_row_then_the_object(monkeypatch, fake_repo):
    fake_repo.append(_photo(5, "end_group"))
    removed = []
    monkeypatch.setattr(story.s3, "delete_run_image", removed.append)
    db = FakeDb()

    await story.delete_story_photo(db, 7, 5, _user(Role.HUB_COORDINATOR))

    assert [row.id for row in db.deleted] == [5]
    assert removed == ["staging/runs/x/story/5.jpg"]


@pytest.mark.asyncio
async def test_caption_edit_keeps_the_process_caption_rule(fake_repo):
    fake_repo.append(_photo(6, "process", "Briefing"))
    with pytest.raises(story.StoryValidationError):
        await story.update_story_photo(
            FakeDb(), 7, 6, _user(Role.HUB_COORDINATOR), StoryPhotoUpdate(caption="  ")
        )
    await story.update_story_photo(
        FakeDb(), 7, 6, _user(Role.HUB_COORDINATOR), StoryPhotoUpdate(caption="Fitting the AirBeams")
    )
    assert fake_repo[0].caption == "Fitting the AirBeams"
