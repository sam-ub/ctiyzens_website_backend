"""Blog business rules: who may write, edit, submit and review posts.

Every registered Cityzen can write. A post stays private until a reviewer
(hub supervisor or admin, see BLOG_REVIEWER_ROLES) approves it, and nobody
reviews their own post. Only the writer edits a post, and only while it is a
draft, has changes requested, or was declined.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import BackgroundTasks
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.exceptions import (
    AppError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
)
from app.models.blog import BlogCategory, BlogPost, BlogStatus
from app.models.user import Role, User
from app.modules.blog import repository
from app.modules.blog.schemas import (
    SUMMARY_MAX,
    BlogAuthorOut,
    BlogFilePresign,
    BlogHubOut,
    BlogImagePresign,
    BlogPostCardOut,
    BlogPostOut,
    BlogPostPublicOut,
    BlogPostWrite,
    BlogRunOut,
    BlogSubmit,
)
from app.modules.media import s3
from app.modules.media.schemas import PresignUploadResponse
from app.modules.notifications import service as notification_service
from app.modules.rbac.permissions import BLOG_REVIEWER_ROLES

logger = logging.getLogger(__name__)

MIN_WORDS = 200
WORDS_PER_MINUTE = 200
EDITABLE_STATUSES = frozenset({BlogStatus.DRAFT, BlogStatus.CHANGES, BlogStatus.DECLINED})

#: ``(route name, object key) -> absolute URL``. The router builds it from the
#: request, because only the request knows the API's own host.
ImageUrlFor = Callable[[str, str], str]

Decision = Literal["approve", "changes", "decline"]

_IMAGE = re.compile(r"(!\[[^\]]*\]\()([^)\s]*)(\))")
# [text](url), but not the ![caption](src) of a photo.
_LINK = re.compile(r"(?<!!)\[([^\]]+)\]\(([^)\s]+)\)")
_ANY_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINE_MARK = re.compile(r"^\s*(?:#{1,6}\s+|>\s?|[-•]\s+|\d+[.)]\s+)", re.MULTILINE)


class BlogValidationError(AppError):
    status_code = 422


# ---------------------------------------------------------------- permissions


def can_review(user: User) -> bool:
    return user.role in BLOG_REVIEWER_ROLES


def is_author(user: User, post: BlogPost) -> bool:
    return post.author_id is not None and post.author_id == user.id


def can_view(user: User, post: BlogPost) -> bool:
    """Published posts are public; drafts are the writer's alone."""

    if post.status == BlogStatus.PUBLISHED or is_author(user, post):
        return True
    return can_review(user) and post.status != BlogStatus.DRAFT


def can_edit(user: User, post: BlogPost) -> bool:
    return is_author(user, post) and post.status in EDITABLE_STATUSES


def can_decide(user: User, post: BlogPost) -> bool:
    return can_review(user) and not is_author(user, post) and post.status == BlogStatus.REVIEW


# ---------------------------------------------------------------- text helpers


def slugify(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug[:80].strip("-") or "post"


def word_count(body: str) -> int:
    return len(body.split())


def read_minutes(body: str) -> int:
    # Rounds half up, like the web app's Math.round.
    return max(1, int(word_count(body) / WORDS_PER_MINUTE + 0.5))


def display_name(user: User | None) -> str:
    """Bylines read like "Ifeoluwa A.": never a full surname."""

    if user is None:
        return "A Cityzen"
    first = (user.first_name or "").strip()
    last = (user.last_name or "").strip()
    if first and last:
        return f"{first} {last[0].upper()}."
    return first or last or "A Cityzen"


def _initials(user: User | None) -> str:
    if user is None:
        return "CZ"
    letters = [part[0] for part in ((user.first_name or "").strip(), (user.last_name or "").strip()) if part]
    return "".join(letters).upper() or "CZ"


def clean_image_src(src: str, url_for: ImageUrlFor) -> str:
    """Return the URL to store for a cover or inline photo, or refuse it.

    Allowed: the site's own photos (``/lived/...``), photos uploaded through
    ``/blog/images/presign``, and run photos. Our own uploads are rewritten
    to the canonical URL, so a lookalike link on another host can't slip
    through by copying our path.
    """

    src = src.strip()
    if src.startswith("data:"):
        raise BlogValidationError("Upload photos instead of pasting them into the post.")
    if src.startswith("/") and not src.startswith("//") and "\\" not in src:
        return src
    if key := s3.blog_image_key_from_url(src):
        return url_for("get_blog_image", key)
    if key := s3.run_image_key_from_url(src):
        return s3.run_image_cdn_url(key) or url_for("get_run_image", key)
    raise BlogValidationError("Use photos uploaded to Cityzens or picked from Cityzens runs.")


def safe_href(href: str) -> bool:
    """A page on this site, a web page or an email address. Mirrors the web app."""

    if href.startswith("/"):
        return not href.startswith("//")
    return href.lower().startswith(("https://", "http://", "mailto:"))


def clean_body(body: str, url_for: ImageUrlFor) -> str:
    for match in _LINK.finditer(body):
        if not safe_href(match[2]):
            raise BlogValidationError(
                "Links must start with https://, http:// or mailto:, or point to a page on this site."
            )
    return _IMAGE.sub(lambda m: f"{m[1]}{clean_image_src(m[2], url_for)}{m[3]}", body)


def excerpt(body: str, limit: int = SUMMARY_MAX) -> str:
    """The card and link-preview summary: the post's opening words, without
    photos or formatting marks. Mirrors ``excerpt`` in the web app's lib/blog.ts."""

    text = _ANY_IMAGE.sub(" ", body)
    text = _LINE_MARK.sub("", text)
    text = _LINK.sub(r"\1", text)
    text = " ".join(text.replace("*", "").split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,;:.-–—") + "…"


def submission_problems(post: BlogPost, data: BlogSubmit) -> list[str]:
    """What's still missing from the "Before you submit" checklist."""

    problems = []
    if not post.title.strip():
        problems.append("add a title")
    if not post.cover_url:
        problems.append("add a cover photo")
    words = word_count(post.body)
    if words < MIN_WORDS:
        problems.append(f"write at least {MIN_WORDS} words ({words} so far)")
    if not data.photo_consent:
        problems.append("confirm everyone recognisable in your photos agreed to be shown")
    if not data.no_personal_details:
        problems.append("confirm the post has no home addresses, phone numbers or other personal details")
    return problems


# ---------------------------------------------------------------- response mapping


def _author_out(user: User | None) -> BlogAuthorOut:
    return BlogAuthorOut(
        id=user.id if user is not None else None,
        name=display_name(user),
        initials=_initials(user),
        role=Role(user.role) if user is not None and user.role else None,
        bio=user.short_bio if user is not None else None,
        photo_url=user.profile_photo_url if user is not None else None,
    )


def _hub_out(post: BlogPost) -> BlogHubOut | None:
    hub = post.hub
    if hub is None:
        return None
    return BlogHubOut(id=hub.id, name=hub.hub_name, city=hub.hub_city)


def _run_out(post: BlogPost, counts: dict[int, int]) -> BlogRunOut | None:
    run = post.run
    if run is None:
        return None
    return BlogRunOut(
        id=run.id,
        title=run.run_name,
        date=run.date,
        distance_km=run.run_distance,
        participant_count=counts.get(run.id, 0),
    )


def _card_fields(post: BlogPost) -> dict[str, Any]:
    return {
        "id": post.id,
        "slug": post.slug,
        "title": post.title,
        "summary": post.summary,
        "cover_url": post.cover_url,
        "category": BlogCategory(post.category),
        "tags": list(post.tags or []),
        "hub": _hub_out(post),
        "author": _author_out(post.author),
        "published_at": post.published_at,
        "word_count": word_count(post.body),
        "read_minutes": read_minutes(post.body),
        "read_count": post.read_count,
        "featured": post.featured,
    }


def card_out(post: BlogPost) -> BlogPostCardOut:
    return BlogPostCardOut(**_card_fields(post))


def public_out(post: BlogPost, counts: dict[int, int]) -> BlogPostPublicOut:
    return BlogPostPublicOut(**_card_fields(post), body=post.body, run=_run_out(post, counts))


def post_out(post: BlogPost, counts: dict[int, int], viewer: User) -> BlogPostOut:
    return BlogPostOut(
        **_card_fields(post),
        body=post.body,
        run=_run_out(post, counts),
        status=BlogStatus(post.status),
        created_at=post.created_at,
        updated_at=post.updated_at,
        submitted_at=post.submitted_at,
        consent_confirmed_at=post.consent_confirmed_at,
        reviewed_at=post.reviewed_at,
        reviewer_name=display_name(post.reviewer) if post.reviewer is not None else None,
        review_note=post.review_note,
        can_edit=can_edit(viewer, post),
        can_review=can_decide(viewer, post),
    )


async def _counts(db: AsyncSession, posts: list[BlogPost]) -> dict[int, int]:
    run_ids = sorted({post.run_id for post in posts if post.run_id is not None})
    return await repository.participant_counts(db, run_ids) if run_ids else {}


async def _posts_out(db: AsyncSession, posts: list[BlogPost], viewer: User) -> list[BlogPostOut]:
    counts = await _counts(db, posts)
    return [post_out(post, counts, viewer) for post in posts]


async def _reload_out(db: AsyncSession, post_id: int, viewer: User) -> BlogPostOut:
    post = await repository.get_post(db, post_id)
    if post is None:
        raise NotFoundError("Post not found.")
    return (await _posts_out(db, [post], viewer))[0]


# ---------------------------------------------------------------- helpers


def _now() -> datetime:
    return datetime.now(UTC)


async def _commit(db: AsyncSession) -> None:
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        # Two saves raced for the same slug; saving again picks a free one.
        raise ConflictError("This post changed while saving. Please save again.") from exc
    except Exception:
        await db.rollback()
        raise


async def _post_or_404(db: AsyncSession, post_id: int) -> BlogPost:
    post = await repository.get_post(db, post_id)
    if post is None:
        raise NotFoundError("Post not found.")
    return post


async def _own_post(db: AsyncSession, post_id: int, user: User) -> BlogPost:
    post = await _post_or_404(db, post_id)
    if not is_author(user, post):
        if can_view(user, post):
            raise PermissionDeniedError("You can only change your own posts.")
        raise NotFoundError("Post not found.")
    return post


def _require_editable(post: BlogPost) -> None:
    if post.status == BlogStatus.REVIEW:
        raise ConflictError("This post is with a reviewer. Withdraw it to edit it again.")
    if post.status == BlogStatus.PUBLISHED:
        raise ConflictError("Published posts can't be edited.")


async def unique_slug(db: AsyncSession, title: str, *, exclude_id: int | None = None) -> str:
    base = slugify(title)
    taken = await repository.slugs_starting_with(db, base, exclude_id=exclude_id)
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


async def _clean_values(
    db: AsyncSession,
    values: dict[str, Any],
    url_for: ImageUrlFor,
) -> dict[str, Any]:
    """Check and normalise the fields being written (only those present)."""

    if values.get("cover_url"):
        values["cover_url"] = clean_image_src(values["cover_url"], url_for)
    if "body" in values:
        values["body"] = clean_body(values["body"], url_for)
        values["summary"] = excerpt(values["body"])
    if "category" in values:
        values["category"] = BlogCategory(values["category"]).value
    if values.get("run_id") is not None and not await repository.run_exists(db, values["run_id"]):
        raise BlogValidationError("That run doesn't exist.")
    return values


# ---------------------------------------------------------------- reads


async def list_published(
    db: AsyncSession,
    *,
    hub_id: int | None,
    category: BlogCategory | None,
    limit: int,
    offset: int,
) -> list[BlogPostCardOut]:
    posts = await repository.list_published(
        db,
        hub_id=hub_id,
        category=category.value if category else None,
        limit=limit,
        offset=offset,
    )
    return [card_out(post) for post in posts]


async def get_published(db: AsyncSession, slug: str) -> BlogPostPublicOut:
    post = await repository.get_published_by_slug(db, slug)
    if post is None:
        raise NotFoundError("Post not found.")
    return public_out(post, await _counts(db, [post]))


async def record_read(db: AsyncSession, post_id: int) -> None:
    if not await repository.increment_reads(db, post_id):
        raise NotFoundError("Post not found.")
    await db.commit()


async def get_post(db: AsyncSession, post_id: int, user: User) -> BlogPostOut:
    post = await _post_or_404(db, post_id)
    if not can_view(user, post):
        raise NotFoundError("Post not found.")
    return (await _posts_out(db, [post], user))[0]


async def list_mine(db: AsyncSession, user: User) -> list[BlogPostOut]:
    return await _posts_out(db, await repository.list_by_author(db, user.id), user)


async def list_review_queue(
    db: AsyncSession,
    user: User,
    *,
    hub_id: int | None,
) -> list[BlogPostOut]:
    if not can_review(user):
        raise PermissionDeniedError("Only supervisors and admins review blog posts.")
    posts = await repository.list_review_queue(db, reviewer_id=user.id, hub_id=hub_id)
    return await _posts_out(db, posts, user)


# ---------------------------------------------------------------- writing


async def create_post(
    db: AsyncSession,
    data: BlogPostWrite,
    user: User,
    url_for: ImageUrlFor,
) -> BlogPostOut:
    values = await _clean_values(db, data.model_dump(), url_for)
    post = BlogPost(
        **values,
        slug=await unique_slug(db, values["title"]),
        author_id=user.id,
        hub_id=user.hub_id,
        status=BlogStatus.DRAFT.value,
    )
    db.add(post)
    await db.flush()
    post_id = post.id
    await _commit(db)
    return await _reload_out(db, post_id, user)


async def update_post(
    db: AsyncSession,
    post_id: int,
    data: BlogPostWrite,
    user: User,
    url_for: ImageUrlFor,
) -> BlogPostOut:
    post = await _own_post(db, post_id, user)
    _require_editable(post)
    values = await _clean_values(db, data.model_dump(exclude_unset=True), url_for)
    for field, value in values.items():
        setattr(post, field, value)
    if "title" in values:
        post.slug = await unique_slug(db, post.title, exclude_id=post.id)
    await _commit(db)
    return await _reload_out(db, post_id, user)


async def delete_post(db: AsyncSession, post_id: int, user: User) -> None:
    """Writers delete their unpublished posts; admins can take any post down.

    Uploaded photos stay in S3: the same photo may be used in another post.
    """

    post = await _post_or_404(db, post_id)
    if user.role != Role.ADMIN:
        if not is_author(user, post):
            if can_view(user, post):
                raise PermissionDeniedError("You can only delete your own posts.")
            raise NotFoundError("Post not found.")
        if post.status == BlogStatus.REVIEW:
            raise ConflictError("This post is with a reviewer. Withdraw it before deleting it.")
        if post.status == BlogStatus.PUBLISHED:
            raise PermissionDeniedError("Ask an admin to take down a published post.")
    await db.delete(post)
    await _commit(db)


async def presign_image(user: User, data: BlogImagePresign, url_for: ImageUrlFor) -> PresignUploadResponse:
    """A one-off S3 POST policy so the browser uploads a photo directly.

    ``file_url`` in the response is what goes in ``cover_url`` or the body.
    """

    try:
        upload = await run_in_threadpool(s3.generate_blog_image_upload, user.id, data.content_type)
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise ServiceUnavailableError("Media uploads are not configured.") from exc
    except s3.S3PresignError as exc:
        logger.exception("Could not generate S3 blog-image upload policy")
        raise ServiceUnavailableError("Media upload service is unavailable.") from exc
    return upload.model_copy(update={"file_url": url_for("get_blog_image", upload.object_key)})


async def presign_file(user: User, data: BlogFilePresign, url_for: ImageUrlFor) -> PresignUploadResponse:
    """A one-off S3 POST policy for a PDF (a report, terms of reference...).

    ``file_url`` in the response is the API's stable ``/blog/files/<key>``
    URL. In a post's body, link to it through the web app's proxy:
    ``[Read the report](/api/blog/files/<key>)``.
    """

    try:
        upload = await run_in_threadpool(s3.generate_blog_file_upload, user.id, data.file_name)
    except s3.S3ConfigurationError as exc:
        logger.error("S3 media configuration is incomplete: %s", exc)
        raise ServiceUnavailableError("Media uploads are not configured.") from exc
    except s3.S3PresignError as exc:
        logger.exception("Could not generate S3 blog-file upload policy")
        raise ServiceUnavailableError("Media upload service is unavailable.") from exc
    return upload.model_copy(update={"file_url": url_for("get_blog_file", upload.object_key)})


# ---------------------------------------------------------------- workflow


async def submit_post(
    db: AsyncSession,
    post_id: int,
    data: BlogSubmit,
    user: User,
) -> BlogPostOut:
    post = await _own_post(db, post_id, user)
    _require_editable(post)
    problems = submission_problems(post, data)
    if problems:
        raise BlogValidationError("Before you submit: " + "; ".join(problems) + ".")

    now = _now()
    post.status = BlogStatus.REVIEW.value
    post.submitted_at = now
    post.consent_confirmed_at = now
    # The old note was for the previous version.
    post.review_note = None
    title = post.title
    await _commit(db)

    reviewers = await notification_service.users_with_roles(db, set(BLOG_REVIEWER_ROLES))
    await notification_service.deliver(
        db,
        reviewers,
        notification_type="blog_submitted",
        title="A blog post is waiting for review",
        body=f"{display_name(user)} submitted “{title}”.",
        href="/dashboard/blog?tab=review",
        background_tasks=None,
        exclude_user_id=user.id,
        queue_email=False,
    )
    return await _reload_out(db, post_id, user)


async def withdraw_post(db: AsyncSession, post_id: int, user: User) -> BlogPostOut:
    post = await _own_post(db, post_id, user)
    if post.status != BlogStatus.REVIEW:
        raise ConflictError("Only posts waiting for review can be withdrawn.")
    post.status = BlogStatus.DRAFT.value
    post.submitted_at = None
    await _commit(db)
    return await _reload_out(db, post_id, user)


_DECISION_STATUS: dict[Decision, BlogStatus] = {
    "approve": BlogStatus.PUBLISHED,
    "changes": BlogStatus.CHANGES,
    "decline": BlogStatus.DECLINED,
}


async def decide_post(
    db: AsyncSession,
    post_id: int,
    user: User,
    decision: Decision,
    *,
    note: str = "",
    background_tasks: BackgroundTasks | None = None,
) -> BlogPostOut:
    post = await _post_or_404(db, post_id)
    if not can_review(user):
        if can_view(user, post):
            raise PermissionDeniedError("Only supervisors and admins review blog posts.")
        raise NotFoundError("Post not found.")
    if is_author(user, post):
        raise PermissionDeniedError("You can't review your own post.")
    if post.status != BlogStatus.REVIEW:
        raise ConflictError("This post isn't waiting for review.")
    cleaned_note = note.strip() or None
    if decision == "changes" and cleaned_note is None:
        raise BlogValidationError("Add a note so the writer knows what to change.")

    now = _now()
    post.status = _DECISION_STATUS[decision].value
    post.reviewer_id = user.id
    post.reviewed_at = now
    post.review_note = None if decision == "approve" else cleaned_note
    if decision == "approve":
        post.published_at = now
    author, title, slug = post.author, post.title, post.slug
    await _commit(db)

    if author is not None:
        await _notify_writer(db, author, decision, post_id, title, slug, cleaned_note, background_tasks)
    return await _reload_out(db, post_id, user)


async def _notify_writer(
    db: AsyncSession,
    author: User,
    decision: Decision,
    post_id: int,
    title: str,
    slug: str,
    note: str | None,
    background_tasks: BackgroundTasks | None,
) -> None:
    if decision == "approve":
        kind, heading, body, href = (
            "blog_published",
            "Your blog post is live",
            f"“{title}” is now on the Cityzens blog.",
            f"/blog/{slug}",
        )
    elif decision == "changes":
        kind, heading, body, href = (
            "blog_changes_requested",
            "Changes requested on your blog post",
            f"A reviewer asked for changes to “{title}”: {note}",
            f"/dashboard/blog/{post_id}/edit",
        )
    else:
        kind, heading, body, href = (
            "blog_declined",
            "Your blog post was declined",
            f"“{title}” won't be published." + (f" Reviewer's note: {note}" if note else ""),
            "/dashboard/blog?tab=mine",
        )
    await notification_service.deliver(
        db,
        [author],
        notification_type=kind,
        title=heading,
        body=body,
        href=href,
        background_tasks=background_tasks,
    )


async def set_featured(db: AsyncSession, post_id: int, featured: bool, user: User) -> BlogPostOut:
    """Pick the public blog's hero post. Featuring one un-features the rest."""

    if not can_review(user):
        raise PermissionDeniedError("Only supervisors and admins choose the featured post.")
    post = await _post_or_404(db, post_id)
    if post.status != BlogStatus.PUBLISHED:
        raise ConflictError("Only published posts can be featured.")
    if featured:
        await repository.clear_featured(db, except_id=post.id)
    post.featured = featured
    await _commit(db)
    return await _reload_out(db, post_id, user)
