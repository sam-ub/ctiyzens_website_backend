"""Request and response contracts for the blog."""

from __future__ import annotations

import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.blog import BlogCategory, BlogStatus
from app.models.user import Role
from app.modules.media.schemas import (
    MAX_BLOG_FILE_BYTES,
    MAX_BLOG_IMAGE_BYTES,
    ProjectImageContentType,
)

TITLE_MAX = 120
SUMMARY_MAX = 160
BODY_MAX = 60_000
TAG_MAX = 40
TAGS_MAX = 10
REVIEW_NOTE_MAX = 2000


class StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------- requests


class BlogPostWrite(StrictSchema):
    """Create a draft (POST) or change some of its fields (PATCH).

    Every field is optional so a writer can save an empty draft. On PATCH only
    the fields sent are changed. The hub comes from the writer's profile, and
    the card summary is built from the opening words of ``body``.
    """

    title: str = Field(default="", max_length=TITLE_MAX)
    body: str = Field(default="", max_length=BODY_MAX)
    cover_url: str | None = Field(default=None, max_length=2048)
    category: BlogCategory = BlogCategory.LIVED_EXPERIENCE
    tags: list[str] = Field(default_factory=list, max_length=20)
    run_id: int | None = Field(default=None, ge=1)

    @field_validator("cover_url")
    @classmethod
    def blank_cover_is_none(cls, value: str | None) -> str | None:
        return value or None

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in value:
            tag = " ".join(raw.split()).strip(",")
            if not tag:
                continue
            if len(tag) > TAG_MAX:
                raise ValueError(f"keep each tag under {TAG_MAX} characters")
            if tag.casefold() in seen:
                continue
            seen.add(tag.casefold())
            cleaned.append(tag)
        if len(cleaned) > TAGS_MAX:
            raise ValueError(f"use at most {TAGS_MAX} tags")
        return cleaned


class BlogSubmit(StrictSchema):
    """The writer's two confirmations from the "Before you submit" checklist."""

    photo_consent: bool
    no_personal_details: bool


class BlogReviewNote(StrictSchema):
    note: str = Field(default="", max_length=REVIEW_NOTE_MAX)


class BlogFeature(StrictSchema):
    featured: bool


class BlogImagePresign(StrictSchema):
    """Ask for a direct-to-S3 upload slot for one cover or inline photo."""

    content_type: ProjectImageContentType
    size_bytes: int = Field(ge=1, le=MAX_BLOG_IMAGE_BYTES)


class BlogFilePresign(StrictSchema):
    """Ask for a direct-to-S3 upload slot for one PDF linked from a post.

    ``file_name`` only names the stored object (and the download); the key
    itself is always built by the server.
    """

    content_type: Literal["application/pdf"]
    size_bytes: int = Field(ge=1, le=MAX_BLOG_FILE_BYTES)
    file_name: str = Field(min_length=1, max_length=255)


# ---------------------------------------------------------------- responses


class BlogAuthorOut(BaseModel):
    """Public byline. Only the first name and last initial are shown."""

    id: int | None
    name: str
    initials: str
    role: Role | None
    bio: str | None
    photo_url: str | None


class BlogHubOut(BaseModel):
    id: int
    name: str | None
    city: str | None


class BlogRunOut(BaseModel):
    """The "From the run" card under a post."""

    id: int
    title: str | None
    date: datetime.date | None
    distance_km: float | None
    participant_count: int


class BlogPostCardOut(BaseModel):
    """A post in a list: everything a card needs, without the body."""

    id: int
    slug: str
    title: str
    summary: str
    cover_url: str | None
    category: BlogCategory
    tags: list[str]
    hub: BlogHubOut | None
    author: BlogAuthorOut
    published_at: datetime.datetime | None
    word_count: int
    read_minutes: int
    read_count: int
    featured: bool


class BlogPostPublicOut(BlogPostCardOut):
    """A published post on the public blog."""

    body: str
    run: BlogRunOut | None


class BlogPostOut(BlogPostPublicOut):
    """A post in the dashboard: adds the workflow state and review details.

    ``can_edit`` and ``can_review`` are worked out for the signed-in viewer.
    """

    status: BlogStatus
    created_at: datetime.datetime
    updated_at: datetime.datetime
    submitted_at: datetime.datetime | None
    consent_confirmed_at: datetime.datetime | None
    reviewed_at: datetime.datetime | None
    reviewer_name: str | None
    review_note: str | None
    can_edit: bool
    can_review: bool
