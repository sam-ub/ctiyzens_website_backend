import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.deps import get_current_user
from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError
from app.db.session import get_db
from app.models.user import Role
from app.modules.blog import service
from app.modules.blog.schemas import BlogFilePresign, BlogImagePresign, BlogPostWrite, BlogSubmit

NOW = datetime.datetime(2026, 11, 14, 10, tzinfo=datetime.UTC)
LONG_BODY = " ".join(["word"] * 210)
API = "https://api.example.org"


def url_for(name: str, key: str) -> str:
    path = {"get_blog_image": "blog/images", "get_blog_file": "blog/files", "get_run_image": "media/run-images"}[name]
    return f"{API}/{path}/{key}"


def _user(role: Role = Role.RUNNER, user_id: int = 11, hub_id: int | None = 3, **extra):
    return SimpleNamespace(
        id=user_id,
        role=role,
        hub_id=hub_id,
        first_name=extra.get("first_name", "Ifeoluwa"),
        last_name=extra.get("last_name", "Adeyemi"),
        short_bio=None,
        profile_photo_url=None,
        is_active=True,
        email=f"user{user_id}@example.org",
    )


WRITER = _user(Role.RUNNER, user_id=11)
OTHER_RUNNER = _user(Role.RUNNER, user_id=12)
SUPERVISOR = _user(Role.HUB_SUPERVISOR, user_id=20, hub_id=None, first_name="Sade", last_name="Okafor")
ADMIN = _user(Role.ADMIN, user_id=30, hub_id=None)
COORDINATOR = _user(Role.HUB_COORDINATOR, user_id=40)


def _post(post_id: int = 1, status: str = "draft", author=WRITER, **fields):
    values = {
        "id": post_id,
        "slug": f"post-{post_id}",
        "title": "What we breathed on Ogudu Road",
        "summary": "Eleven of us walked 2.7 km with four sensors.",
        "body": LONG_BODY,
        "cover_url": "/lived/group-walking.jpg",
        "category": "lived_experience",
        "tags": ["Air quality"],
        "status": status,
        "author_id": author.id if author else None,
        "author": author,
        "hub_id": 3,
        "hub": SimpleNamespace(id=3, hub_name="Lagos Hub", hub_city="Lagos"),
        "run_id": None,
        "run": None,
        "submitted_at": None,
        "consent_confirmed_at": None,
        "reviewed_at": None,
        "reviewer_id": None,
        "reviewer": None,
        "review_note": None,
        "published_at": None,
        "read_count": 0,
        "featured": False,
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(fields)
    return SimpleNamespace(**values)


class FakeDb:
    """Writes straight into the ``store`` fixture, which the fake repository reads."""

    def __init__(self, store: dict):
        self.store = store
        self.commits = 0
        self.deleted = []

    def add(self, row):
        row.id = max((key for key in self.store if isinstance(key, int)), default=0) + 1
        row.created_at = row.updated_at = NOW
        row.author = WRITER if row.author_id == WRITER.id else None
        row.reviewer = row.hub = row.run = None
        row.read_count, row.featured = 0, False
        for name in ("submitted_at", "consent_confirmed_at", "reviewed_at", "review_note", "published_at"):
            setattr(row, name, None)
        self.store[row.id] = row

    async def flush(self):
        pass

    async def delete(self, row):
        self.deleted.append(row)
        self.store.pop(row.id, None)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        pass


@pytest.fixture
def store(monkeypatch):
    posts: dict = {}
    calls: dict = {"cleared": [], "notified": [], "reads": []}

    async def get_post(_db, post_id):
        return posts.get(post_id)

    async def slugs_starting_with(_db, base, exclude_id=None):
        rows = [post for key, post in posts.items() if isinstance(key, int)]
        return {p.slug for p in rows if p.id != exclude_id and (p.slug == base or p.slug.startswith(f"{base}-"))}

    async def run_exists(_db, run_id):
        return run_id == 65

    async def participant_counts(_db, run_ids):
        return {run_id: 11 for run_id in run_ids}

    async def clear_featured(_db, *, except_id):
        calls["cleared"].append(except_id)

    async def increment_reads(_db, post_id):
        post = posts.get(post_id)
        if post is None or post.status != "published":
            return False
        post.read_count += 1
        return True

    async def users_with_roles(_db, roles):
        return [u for u in (SUPERVISOR, ADMIN) if u.role in roles]

    async def deliver(_db, users, **kwargs):
        calls["notified"].append({"users": [u.id for u in users], **kwargs})

    monkeypatch.setattr(service.repository, "get_post", get_post)
    monkeypatch.setattr(service.repository, "slugs_starting_with", slugs_starting_with)
    monkeypatch.setattr(service.repository, "run_exists", run_exists)
    monkeypatch.setattr(service.repository, "participant_counts", participant_counts)
    monkeypatch.setattr(service.repository, "clear_featured", clear_featured)
    monkeypatch.setattr(service.repository, "increment_reads", increment_reads)
    monkeypatch.setattr(service.notification_service, "users_with_roles", users_with_roles)
    monkeypatch.setattr(service.notification_service, "deliver", deliver)
    monkeypatch.setattr(service, "_now", lambda: NOW)
    posts["calls"] = calls  # recorded side effects, for assertions
    return posts


@pytest.fixture
def staging(monkeypatch):
    monkeypatch.setattr(service.s3.settings, "FOLDER", "staging")
    monkeypatch.setattr(service.s3.settings, "MEDIA_CDN_URL", "")


# ---------------------------------------------------------------- text helpers


def test_slugify_matches_the_web_apps_slugs():
    assert service.slugify("What we breathed on Ogudu Road") == "what-we-breathed-on-ogudu-road"
    assert service.slugify("“Dirty dey kill”: making our placards") == "dirty-dey-kill-making-our-placards"
    assert service.slugify("Café à Lagos!") == "cafe-a-lagos"
    assert service.slugify("   ") == "post"
    long = service.slugify("a " * 100)
    assert len(long) <= 80 and not long.endswith("-")


def test_reading_time_rounds_like_the_web_app():
    assert service.word_count("  one two\n\nthree ") == 3
    assert service.read_minutes("") == 1
    assert service.read_minutes(" ".join(["w"] * 300)) == 2  # 1.5 rounds up
    assert service.read_minutes(" ".join(["w"] * 250)) == 1


def test_byline_shows_first_name_and_last_initial_only():
    assert service.display_name(WRITER) == "Ifeoluwa A."
    assert service.display_name(_user(first_name="Kofi", last_name="")) == "Kofi"
    assert service.display_name(None) == "A Cityzen"


# ---------------------------------------------------------------- photos


def test_site_photos_and_our_uploads_are_allowed(staging):
    assert service.clean_image_src("/lived/street-walk.jpg", url_for) == "/lived/street-walk.jpg"
    ours = f"{API}/blog/images/staging/blog/11/abc.jpg"
    assert service.clean_image_src(ours, url_for) == ours
    run_photo = f"{API}/media/run-images/staging/runs/ogudu/story/1.jpg"
    assert service.clean_image_src(run_photo, url_for) == run_photo


def test_lookalike_hosts_are_rewritten_to_our_own_url(staging):
    sneaky = "https://evil.example.com/blog/images/staging/blog/11/abc.jpg"
    assert service.clean_image_src(sneaky, url_for) == f"{API}/blog/images/staging/blog/11/abc.jpg"


def test_run_photos_use_the_cdn_when_there_is_one(staging, monkeypatch):
    monkeypatch.setattr(service.s3.settings, "MEDIA_CDN_URL", "https://cdn.example.org")
    src = f"{API}/media/run-images/staging/runs/ogudu/story/1.jpg"
    assert service.clean_image_src(src, url_for) == "https://cdn.example.org/staging/runs/ogudu/story/1.jpg"


@pytest.mark.parametrize(
    ("src", "message"),
    [
        ("data:image/jpeg;base64,AAAA", "Upload photos"),
        ("https://example.com/photo.jpg", "uploaded to Cityzens"),
        ("//example.com/photo.jpg", "uploaded to Cityzens"),
        ("javascript:alert(1)", "uploaded to Cityzens"),
        (f"{API}/blog/images/staging/blog/../../secrets.jpg", "uploaded to Cityzens"),
    ],
)
def test_other_photo_sources_are_refused(staging, src, message):
    with pytest.raises(service.BlogValidationError, match=message):
        service.clean_image_src(src, url_for)


def test_body_photos_are_checked_and_canonicalised(staging):
    body = "Intro.\n\n![The drain](https://x.example/blog/images/staging/blog/11/a.jpg)\n\nEnd."
    assert service.clean_body(body, url_for) == (
        f"Intro.\n\n![The drain]({API}/blog/images/staging/blog/11/a.jpg)\n\nEnd."
    )
    with pytest.raises(service.BlogValidationError):
        service.clean_body("![x](data:image/png;base64,AAAA)", url_for)


def test_summary_is_the_opening_words_without_formatting():
    body = (
        "![Cover](/lived/a.jpg)\n\n## The walk\n\nWe set off from **Ogudu** at three, with "
        "[four sensors](https://www.habitatmap.org/airbeam).\n\n1. First stop\n2. Second stop"
    )
    assert service.excerpt(body) == (
        "The walk We set off from Ogudu at three, with four sensors. First stop Second stop"
    )
    long = service.excerpt(" ".join(["breathing"] * 40))
    assert len(long) <= 160 and long.endswith("…") and not long.endswith(" …")


@pytest.mark.parametrize(
    "href",
    ["https://who.int/air", "http://example.org", "mailto:hub@example.org", "/runs/65", "/blog/x"],
)
def test_safe_links_are_kept(staging, href):
    body = f"See [this page]({href}) for more."
    assert service.clean_body(body, url_for) == body


@pytest.mark.parametrize("href", ["javascript:alert(1)", "data:text/html,hi", "//evil.example", "ftp://x"])
def test_unsafe_links_are_refused(staging, href):
    with pytest.raises(service.BlogValidationError, match="Links must"):
        service.clean_body(f"Click [here]({href}).", url_for)


def test_emojis_and_symbols_are_kept_everywhere_but_the_slug():
    write = BlogPostWrite(
        title="🌍 Clean air for Lagos 💨",
        tags=["Air 💨", "₦ & €"],
        body="PM2.5 hit 148 µg/m³ (≈ 9.8× the WHO limit) 😷 — “wow” #air @hub",
    )
    assert write.title == "🌍 Clean air for Lagos 💨"
    assert write.tags == ["Air 💨", "₦ & €"]
    assert service.excerpt(write.body) == write.body
    assert service.slugify(write.title) == "clean-air-for-lagos"
    assert service.slugify("😷😷😷") == "post"
    # A summary is cut on whole characters, never through an emoji.
    cut = service.excerpt(" ".join(["🌍🌍🌍🌍"] * 60))
    assert len(cut) <= 160 and cut.endswith("🌍…")


def test_summary_can_no_longer_be_sent():
    with pytest.raises(ValidationError):
        BlogPostWrite.model_validate({"summary": "Hand-written"})


def test_tags_are_trimmed_deduplicated_and_capped():
    assert BlogPostWrite(tags=[" Air  quality ", "air quality", "", "Waste,"]).tags == ["Air quality", "Waste"]
    with pytest.raises(ValidationError):
        BlogPostWrite(tags=[f"t{i}" for i in range(11)])
    assert len(BlogPostWrite(tags=[f"t{i}" for i in range(10)]).tags) == 10
    with pytest.raises(ValidationError):
        BlogPostWrite(tags=["x" * 41])
    assert BlogPostWrite(cover_url="  ").cover_url is None


def test_blog_image_keys_stay_in_the_writers_folder(staging):
    assert service.s3.validate_blog_image_key("staging/blog/11/a.jpg") == "staging/blog/11/a.jpg"
    for bad in ("staging/runs/x/a.jpg", "staging/blog/../x/a.jpg", "staging/blog/abc/a.jpg", "prod/blog/11/a.jpg"):
        with pytest.raises(ValueError):
            service.s3.validate_blog_image_key(bad)


def test_s3_policy_pins_the_writers_folder_type_and_10_mb_cap(monkeypatch, staging):
    captured = {}

    class Client:
        def generate_presigned_post(self, **kwargs):
            captured.update(kwargs)
            return {"url": "https://bucket.s3.amazonaws.com/", "fields": {"key": kwargs["Key"]}}

    monkeypatch.setattr(service.s3, "get_s3_client", Client)
    monkeypatch.setattr(service.s3.settings, "S3_BUCKET_NAME", "bucket")

    out = service.s3.generate_blog_image_upload(11, "image/png")

    assert out.object_key.startswith("staging/blog/11/") and out.object_key.endswith(".png")
    assert {"Content-Type": "image/png"} in captured["Conditions"]
    assert ["content-length-range", 1, 10 * 1024 * 1024] in captured["Conditions"]


@pytest.mark.asyncio
async def test_presign_returns_the_stable_api_url(monkeypatch, staging):
    from app.modules.media.schemas import PresignUploadResponse

    monkeypatch.setattr(
        service.s3,
        "generate_blog_image_upload",
        lambda user_id, content_type: PresignUploadResponse(
            upload_url="https://bucket/", upload_fields={}, object_key=f"staging/blog/{user_id}/k.jpg",
            file_url="https://bucket.s3/staging/blog/11/k.jpg", expires_in=900,
        ),
    )
    out = await service.presign_image(WRITER, BlogImagePresign(content_type="image/jpeg", size_bytes=1), url_for)
    assert out.file_url == f"{API}/blog/images/staging/blog/11/k.jpg"


# ---------------------------------------------------------------- visibility


def test_who_can_see_a_post():
    draft, review, published = _post(status="draft"), _post(status="review"), _post(status="published")
    assert service.can_view(WRITER, draft)
    assert not service.can_view(OTHER_RUNNER, draft)
    assert not service.can_view(SUPERVISOR, draft)
    assert service.can_view(SUPERVISOR, review)
    assert not service.can_view(COORDINATOR, review)
    assert service.can_view(OTHER_RUNNER, published)


# ---------------------------------------------------------------- writing


@pytest.mark.asyncio
async def test_new_draft_takes_the_writers_hub_and_a_free_slug(store, staging):
    store[1] = _post(1, status="published", slug="the-drain-nobody-owns")
    db = FakeDb(store)

    out = await service.create_post(
        db,
        BlogPostWrite(title="The drain nobody owns", cover_url=f"{API}/blog/images/staging/blog/11/c.jpg", run_id=65),
        WRITER,
        url_for,
    )

    assert out.status == "draft"
    assert out.slug == "the-drain-nobody-owns-2"
    assert out.summary == ""
    row = store[out.id]
    assert (row.author_id, row.hub_id, row.run_id) == (WRITER.id, 3, 65)
    assert out.can_edit is True and out.can_review is False


@pytest.mark.asyncio
async def test_linking_a_run_that_does_not_exist_is_refused(store):
    with pytest.raises(service.BlogValidationError, match="run"):
        await service.create_post(FakeDb(store), BlogPostWrite(run_id=999), WRITER, url_for)


@pytest.mark.asyncio
async def test_patch_changes_only_the_fields_sent_and_refreshes_the_slug(store):
    store[1] = _post(1, status="changes", slug="old-title", summary="Keep me")
    await service.update_post(FakeDb(store), 1, BlogPostWrite.model_validate({"title": "New title"}), WRITER, url_for)
    assert store[1].title == "New title"
    assert store[1].slug == "new-title"
    assert store[1].summary == "Keep me"

    await service.update_post(
        FakeDb(store), 1, BlogPostWrite.model_validate({"body": "Every rainy season the drain overflows."}), WRITER, url_for
    )
    assert store[1].summary == "Every rainy season the drain overflows."


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "message"), [("review", "Withdraw"), ("published", "can't be edited")])
async def test_posts_in_review_or_published_cannot_be_edited(store, status, message):
    store[1] = _post(1, status=status)
    with pytest.raises(ConflictError, match=message):
        await service.update_post(FakeDb(store), 1, BlogPostWrite(title="x"), WRITER, url_for)


@pytest.mark.asyncio
async def test_only_the_writer_edits_and_others_drafts_stay_hidden(store):
    store[1] = _post(1, status="draft")
    store[2] = _post(2, status="published")
    with pytest.raises(NotFoundError):
        await service.update_post(FakeDb(store), 1, BlogPostWrite(title="x"), OTHER_RUNNER, url_for)
    with pytest.raises(PermissionDeniedError):
        await service.update_post(FakeDb(store), 2, BlogPostWrite(title="x"), SUPERVISOR, url_for)


# ---------------------------------------------------------------- workflow


@pytest.mark.asyncio
async def test_submit_lists_everything_still_missing(store):
    store[1] = _post(1, title="", cover_url=None, summary="", body="Too short.")
    with pytest.raises(service.BlogValidationError) as err:
        await service.submit_post(FakeDb(store), 1, BlogSubmit(photo_consent=False, no_personal_details=True), WRITER)
    message = err.value.detail
    for bit in ("title", "cover photo", "200 words (2 so far)", "agreed to be shown"):
        assert bit in message
    assert "personal details" not in message
    assert store[1].status == "draft"


@pytest.mark.asyncio
async def test_submit_sends_the_post_to_reviewers(store):
    store[1] = _post(1, status="changes", review_note="Say where the drain is.")
    out = await service.submit_post(FakeDb(store), 1, BlogSubmit(photo_consent=True, no_personal_details=True), WRITER)

    assert out.status == "review"
    assert store[1].submitted_at == NOW and store[1].consent_confirmed_at == NOW
    assert store[1].review_note is None
    [note] = store["calls"]["notified"]
    assert note["users"] == [SUPERVISOR.id, ADMIN.id]
    assert note["queue_email"] is False
    assert note["exclude_user_id"] == WRITER.id


@pytest.mark.asyncio
async def test_withdraw_only_from_review(store):
    store[1] = _post(1, status="review", submitted_at=NOW)
    out = await service.withdraw_post(FakeDb(store), 1, WRITER)
    assert out.status == "draft" and store[1].submitted_at is None
    with pytest.raises(ConflictError):
        await service.withdraw_post(FakeDb(store), 1, WRITER)


@pytest.mark.asyncio
async def test_supervisor_approves_and_the_writer_is_told(store):
    store[1] = _post(1, status="review", slug="ogudu", review_note="old")
    out = await service.decide_post(FakeDb(store), 1, SUPERVISOR, "approve")

    assert out.status == "published"
    assert out.published_at == NOW
    assert store[1].reviewer_id == SUPERVISOR.id and store[1].review_note is None
    [note] = store["calls"]["notified"]
    assert note["users"] == [WRITER.id]
    assert note["notification_type"] == "blog_published"
    assert note["href"] == "/blog/ogudu"


@pytest.mark.asyncio
async def test_nobody_reviews_their_own_post(store):
    store[1] = _post(1, status="review", author=SUPERVISOR)
    with pytest.raises(PermissionDeniedError, match="your own"):
        await service.decide_post(FakeDb(store), 1, SUPERVISOR, "approve")


@pytest.mark.asyncio
@pytest.mark.parametrize("user", [OTHER_RUNNER, COORDINATOR])
async def test_only_supervisors_and_admins_review(store, user):
    store[1] = _post(1, status="review")
    with pytest.raises((PermissionDeniedError, NotFoundError)):
        await service.decide_post(FakeDb(store), 1, user, "approve")
    assert store[1].status == "review"


@pytest.mark.asyncio
async def test_requesting_changes_needs_a_note(store):
    store[1] = _post(1, status="review")
    with pytest.raises(service.BlogValidationError, match="note"):
        await service.decide_post(FakeDb(store), 1, ADMIN, "changes", note="   ")
    out = await service.decide_post(FakeDb(store), 1, ADMIN, "changes", note=" Blur the faces. ")
    assert out.status == "changes" and out.review_note == "Blur the faces."
    assert store["calls"]["notified"][0]["href"] == "/dashboard/blog/1/edit"


@pytest.mark.asyncio
async def test_decline_note_is_optional_and_decisions_need_a_post_in_review(store):
    store[1] = _post(1, status="review")
    out = await service.decide_post(FakeDb(store), 1, ADMIN, "decline")
    assert out.status == "declined" and out.review_note is None
    with pytest.raises(ConflictError):
        await service.decide_post(FakeDb(store), 1, ADMIN, "approve")


@pytest.mark.asyncio
async def test_declined_posts_can_be_reworked_and_resubmitted(store):
    store[1] = _post(1, status="declined", review_note="Off topic.")
    await service.update_post(FakeDb(store), 1, BlogPostWrite.model_validate({"title": "Better title"}), WRITER, url_for)
    out = await service.submit_post(FakeDb(store), 1, BlogSubmit(photo_consent=True, no_personal_details=True), WRITER)
    assert out.status == "review"


# ---------------------------------------------------------------- delete, feature, reads


@pytest.mark.asyncio
async def test_delete_rules(store):
    store[1] = _post(1, status="draft")
    store[2] = _post(2, status="published")
    store[3] = _post(3, status="review")
    await service.delete_post(FakeDb(store), 1, WRITER)
    assert 1 not in store
    with pytest.raises(PermissionDeniedError, match="admin"):
        await service.delete_post(FakeDb(store), 2, WRITER)
    with pytest.raises(ConflictError, match="Withdraw"):
        await service.delete_post(FakeDb(store), 3, WRITER)
    await service.delete_post(FakeDb(store), 2, ADMIN)
    assert 2 not in store


@pytest.mark.asyncio
async def test_featuring_a_post_unfeatures_the_others(store):
    store[1] = _post(1, status="published", featured=True)
    store[2] = _post(2, status="draft")
    out = await service.set_featured(FakeDb(store), 1, True, SUPERVISOR)
    assert out.featured is True
    assert store["calls"]["cleared"] == [1]
    with pytest.raises(ConflictError):
        await service.set_featured(FakeDb(store), 2, True, SUPERVISOR)
    with pytest.raises(PermissionDeniedError):
        await service.set_featured(FakeDb(store), 1, True, WRITER)


@pytest.mark.asyncio
async def test_reads_count_only_on_published_posts(store):
    store[1] = _post(1, status="published")
    store[2] = _post(2, status="draft")
    await service.record_read(FakeDb(store), 1)
    assert store[1].read_count == 1
    with pytest.raises(NotFoundError):
        await service.record_read(FakeDb(store), 2)


def test_public_post_carries_the_run_card_and_no_review_details():
    post = _post(
        1,
        status="published",
        published_at=NOW,
        run_id=65,
        run=SimpleNamespace(id=65, run_name="Ogudu Activation Walk", date=datetime.date(2026, 7, 7), run_distance=2.7),
        review_note="internal",
    )
    out = service.public_out(post, {65: 11})
    assert out.run.participant_count == 11 and out.run.distance_km == 2.7
    assert out.author.name == "Ifeoluwa A."
    assert out.read_minutes == 1
    assert "review_note" not in out.model_dump()


# ---------------------------------------------------------------- routing


@pytest.fixture
def client():
    import main

    async def no_db():
        yield None

    main.app.dependency_overrides[get_db] = no_db
    main.app.dependency_overrides[get_current_user] = lambda: WRITER
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_routes_resolve_to_the_right_handlers(client, monkeypatch):
    seen = []

    async def presign(user, data, url_for):
        seen.append(("presign", url_for("get_blog_image", "staging/blog/11/k.jpg")))
        return {"upload_url": "u", "upload_fields": {}, "object_key": "k", "file_url": "f", "expires_in": 1}

    async def by_slug(_db, slug):
        seen.append(("slug", slug))
        raise NotFoundError("Post not found.")

    monkeypatch.setattr(service, "presign_image", presign)
    monkeypatch.setattr(service, "get_published", by_slug)
    monkeypatch.setattr(service.s3, "generate_blog_image_download", lambda key: f"https://signed/{key}")

    assert client.post("/blog/images/presign", json={"content_type": "image/jpeg", "size_bytes": 10}).status_code == 200
    assert client.get("/blog/posts/by-slug/ogudu").status_code == 404
    image = client.get("/blog/images/staging/blog/11/k.jpg", follow_redirects=False)
    assert image.status_code == 307 and image.headers["location"] == "https://signed/staging/blog/11/k.jpg"
    assert seen == [("presign", "http://testserver/blog/images/staging/blog/11/k.jpg"), ("slug", "ogudu")]
    assert client.post("/blog/posts/1/submit", json={"photo_consent": True}).status_code == 422


# ---------------------------------------------------------------- PDFs


def test_blog_file_presign_accepts_only_pdfs_up_to_30_mb():
    ok = BlogFilePresign(content_type="application/pdf", size_bytes=30 * 1024 * 1024, file_name="report.pdf")
    assert ok.file_name == "report.pdf"
    with pytest.raises(ValidationError):
        BlogFilePresign(content_type="image/png", size_bytes=10, file_name="a.png")
    with pytest.raises(ValidationError):
        BlogFilePresign(content_type="application/pdf", size_bytes=30 * 1024 * 1024 + 1, file_name="a.pdf")


def test_blog_file_keys_are_readable_and_stay_in_the_writers_folder(staging):
    key = service.s3.build_blog_file_key(11, "C:\\Users\\me\\Lagos Workshop Report (Final).PDF")
    assert key.startswith("staging/blog-files/11/") and key.endswith("-lagos-workshop-report-final.pdf")
    assert service.s3.validate_blog_file_key(key) == key
    for bad in (
        "staging/blog/11/0123456789abcdef-a.pdf",
        "staging/blog-files/../0123456789abcdef-a.pdf",
        "staging/blog-files/abc/0123456789abcdef-a.pdf",
        "staging/blog-files/11/a.pdf",
        "staging/blog-files/11/0123456789abcdef-a.exe",
        "prod/blog-files/11/0123456789abcdef-a.pdf",
    ):
        with pytest.raises(ValueError):
            service.s3.validate_blog_file_key(bad)
    # Photo keys and file keys never pass for each other.
    with pytest.raises(ValueError):
        service.s3.validate_blog_image_key(key)


def test_s3_policy_pins_pdf_type_and_30_mb_cap(monkeypatch, staging):
    captured = {}

    class Client:
        def generate_presigned_post(self, **kwargs):
            captured.update(kwargs)
            return {"url": "https://bucket.s3.amazonaws.com/", "fields": {"key": kwargs["Key"]}}

    monkeypatch.setattr(service.s3, "get_s3_client", Client)
    monkeypatch.setattr(service.s3.settings, "S3_BUCKET_NAME", "bucket")

    out = service.s3.generate_blog_file_upload(11, "report.pdf")

    assert out.object_key.startswith("staging/blog-files/11/") and out.object_key.endswith("-report.pdf")
    assert {"Content-Type": "application/pdf"} in captured["Conditions"]
    assert ["content-length-range", 1, 30 * 1024 * 1024] in captured["Conditions"]


def test_blog_file_download_names_the_file_without_the_random_part(monkeypatch, staging):
    captured = {}

    class Client:
        def generate_presigned_url(self, op, Params, ExpiresIn):
            captured.update(Params)
            return "https://signed"

    monkeypatch.setattr(service.s3, "get_s3_client", Client)
    monkeypatch.setattr(service.s3.settings, "S3_BUCKET_NAME", "bucket")

    assert service.s3.generate_blog_file_download("staging/blog-files/11/0123456789abcdef-report.pdf") == "https://signed"
    assert captured["ResponseContentDisposition"] == 'inline; filename="report.pdf"'
    assert captured["ResponseContentType"] == "application/pdf"


@pytest.mark.asyncio
async def test_file_presign_returns_the_stable_api_url(monkeypatch, staging):
    from app.modules.media.schemas import PresignUploadResponse

    monkeypatch.setattr(
        service.s3,
        "generate_blog_file_upload",
        lambda user_id, file_name: PresignUploadResponse(
            upload_url="https://bucket/", upload_fields={}, object_key=f"staging/blog-files/{user_id}/k-report.pdf",
            file_url="https://bucket.s3/staging/blog-files/11/k-report.pdf", expires_in=900,
        ),
    )
    data = BlogFilePresign(content_type="application/pdf", size_bytes=1, file_name="report.pdf")
    out = await service.presign_file(WRITER, data, url_for)
    assert out.file_url == f"{API}/blog/files/staging/blog-files/11/k-report.pdf"


def test_file_routes_resolve(client, monkeypatch):
    seen = []

    async def presign(user, data, url_for):
        seen.append(url_for("get_blog_file", "staging/blog-files/11/k-report.pdf"))
        return {"upload_url": "u", "upload_fields": {}, "object_key": "k", "file_url": "f", "expires_in": 1}

    monkeypatch.setattr(service, "presign_file", presign)
    monkeypatch.setattr(service.s3, "generate_blog_file_download", lambda key: f"https://signed/{key}")

    body = {"content_type": "application/pdf", "size_bytes": 10, "file_name": "report.pdf"}
    assert client.post("/blog/files/presign", json=body).status_code == 200
    assert seen == ["http://testserver/blog/files/staging/blog-files/11/k-report.pdf"]
    pdf = client.get("/blog/files/staging/blog-files/11/0123456789abcdef-report.pdf", follow_redirects=False)
    assert pdf.status_code == 307 and pdf.headers["location"].startswith("https://signed/")
    assert client.post("/blog/files/presign", json={**body, "content_type": "image/png"}).status_code == 422


def test_a_post_may_link_to_its_pdf_through_the_web_apps_proxy():
    body = LONG_BODY + "\n\n[Read the full report](/api/blog/files/staging/blog-files/11/0123456789abcdef-report.pdf)"
    assert service.clean_body(body, url_for) == body
