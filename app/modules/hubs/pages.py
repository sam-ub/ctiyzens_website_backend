"""
Hub pages: the public page for one hub, and the dashboard editor behind it.

Coordinators write the text, lists, images and links (stored on hub_pages).
Everything that changes on its own is read live here instead: the hub's
counts, its upcoming and recent runs, its coordinators and run leaders (from
their own profiles) and its published blog posts.
"""

from __future__ import annotations

import datetime
import re
import unicodedata

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError
from app.models.aircast import AircastSession, AircastSessionMeasurement
from app.models.hub import Hub
from app.models.hub_page import HubPage
from app.models.run import Run, RunBooking
from app.models.user import Role, User
from app.modules.blog import repository as blog_repository
from app.modules.hubs.schemas import (
    HubPageContent,
    HubPageCounts,
    HubPageEditOut,
    HubPageHubOut,
    HubPageOut,
    HubPagePersonOut,
    HubPageRunOut,
    HubPageStoryOut,
    HubPageWrite,
)

PUBLISHED_RUN_STATUSES = ("publish", "published", "approved")
#: Roles that may edit any hub's page and change its slug.
NETWORK_EDITOR_ROLES = frozenset({Role.ADMIN, Role.HUB_SUPERVISOR})
UPCOMING_LIMIT = 3
RECENT_LIMIT = 3
STORY_LIMIT = 3
#: Enough for any hub today; the page shows 8 and opens the rest on request.
RUN_LEADER_LIMIT = 200
BIO_LIMIT = 400

ROLE_LABELS = {
    Role.HUB_COORDINATOR: "Hub coordinator",
    Role.RUN_LEADER: "Run leader",
}


# ---------------------------------------------------------------- helpers


def slugify(value: str | None) -> str:
    """"Addis Ababa" -> "addis-ababa", matching the website's hub ids."""

    text = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:80]


def can_edit(user: User, hub_id: int) -> bool:
    if user.role in NETWORK_EDITOR_ROLES:
        return True
    return user.role == Role.HUB_COORDINATOR and user.hub_id == hub_id


def _today() -> datetime.date:
    return datetime.datetime.now(datetime.UTC).date()


def _hub_out(hub: Hub) -> HubPageHubOut:
    return HubPageHubOut(
        id=hub.id,
        name=hub.hub_name,
        city=hub.hub_city,
        country=hub.country,
        address=hub.hub_address,
        hosting_organisation=hub.hosting_organisation,
        hosting_organisation_url=hub.hosting_organisation_url,
    )


def _content(raw: dict | None) -> HubPageContent:
    """Read stored content. A row saved under an older schema still loads:
    anything that no longer validates is dropped rather than breaking the page."""

    try:
        return HubPageContent.model_validate(raw or {})
    except ValidationError:
        known = {
            key: value
            for key, value in (raw or {}).items()
            if key in HubPageContent.model_fields
        }
        cleaned: dict = {}
        for key, value in known.items():
            try:
                HubPageContent.model_validate({key: value})
            except ValidationError:
                continue
            cleaned[key] = value
        return HubPageContent.model_validate(cleaned)


def _initials(first: str | None, last: str | None) -> str:
    letters = [part.strip()[0] for part in (first, last) if part and part.strip()]
    return "".join(letters).upper() or "C"


def _short(text: str | None, limit: int = BIO_LIMIT) -> str | None:
    if not text:
        return None
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0] + "…"


def person_out(user: User, *, full_name: bool) -> HubPagePersonOut:
    """Coordinators are the hub's public contacts, so they get their full
    name. Run leaders are volunteers: first name and last initial, as on blog
    bylines."""

    first = (user.first_name or "").strip()
    last = (user.last_name or "").strip()
    if full_name:
        name = " ".join(part for part in (first, last) if part)
    else:
        name = f"{first} {last[0].upper()}." if first and last else first or last
    role = Role(user.role) if user.role else None
    return HubPagePersonOut(
        id=user.id,
        name=name or "A Cityzen",
        initials=_initials(first, last),
        role=ROLE_LABELS.get(role, "Cityzen"),
        bio=_short(user.short_bio),
        photo_url=user.profile_photo_url or None,
    )


def fallback_person_out(person) -> HubPagePersonOut:
    parts = person.name.split()
    return HubPagePersonOut(
        id=None,
        name=person.name,
        initials=_initials(parts[0] if parts else "", parts[-1] if len(parts) > 1 else ""),
        role=person.role or ROLE_LABELS[Role.HUB_COORDINATOR],
        bio=_short(person.bio) if person.bio else None,
        photo_url=person.photo_url,
    )


# ---------------------------------------------------------------- live data


async def _counts(db: AsyncSession, hub_id: int) -> HubPageCounts:
    cityzens = await db.scalar(
        select(func.count(User.id)).where(User.hub_id == hub_id, User.is_active.is_(True))
    )
    runs_held = await db.scalar(
        select(func.count(Run.id)).where(
            Run.hub_ref_id == hub_id,
            Run.cct_status.in_(PUBLISHED_RUN_STATUSES),
            Run.date.is_not(None),
            Run.date <= _today(),
        )
    )
    readings = await db.scalar(
        select(func.count())
        .select_from(AircastSessionMeasurement)
        .join(AircastSession, AircastSession.id == AircastSessionMeasurement.session_id)
        .join(Run, Run.id == AircastSession.run_id)
        .where(Run.hub_ref_id == hub_id)
    )
    return HubPageCounts(
        cityzens=int(cityzens or 0),
        runs_held=int(runs_held or 0),
        air_readings=int(readings or 0),
    )


async def _runs(db: AsyncSession, hub_id: int) -> tuple[list[HubPageRunOut], list[HubPageRunOut]]:
    today = _today()
    published = (
        Run.hub_ref_id == hub_id,
        Run.cct_status.in_(PUBLISHED_RUN_STATUSES),
        Run.date.is_not(None),
    )
    upcoming = list(
        (
            await db.execute(
                select(Run)
                .where(*published, Run.date > today)
                .order_by(Run.date.asc(), Run.starting_time.asc().nulls_last(), Run.id)
                .limit(UPCOMING_LIMIT)
            )
        ).scalars()
    )
    recent = list(
        (
            await db.execute(
                select(Run)
                .where(*published, Run.date <= today)
                .order_by(Run.date.desc(), Run.id.desc())
                .limit(RECENT_LIMIT)
            )
        ).scalars()
    )
    run_ids = [run.id for run in (*upcoming, *recent)]
    participants: dict[int, int] = {}
    if run_ids:
        rows = await db.execute(
            select(RunBooking.run_id, func.count(RunBooking.id))
            .where(RunBooking.run_id.in_(run_ids))
            .group_by(RunBooking.run_id)
        )
        participants = {int(run_id): int(count) for run_id, count in rows}

    def out(run: Run) -> HubPageRunOut:
        return HubPageRunOut(
            id=run.id,
            name=run.run_name,
            date=run.date,
            starting_time=run.starting_time,
            starting_location=run.starting_location or run.starting_address,
            distance_km=run.run_distance,
            public_slug=run.public_slug,
            participants=participants.get(run.id, 0),
        )

    return [out(run) for run in upcoming], [out(run) for run in recent]


async def _people(db: AsyncSession, hub_id: int, role: Role, limit: int) -> list[User]:
    result = await db.execute(
        select(User)
        .where(User.hub_id == hub_id, User.role == role, User.is_active.is_(True))
        .order_by(func.lower(User.first_name), func.lower(User.last_name), User.id)
        .limit(limit)
    )
    return list(result.scalars().all())


async def _stories(db: AsyncSession, hub_id: int) -> list[HubPageStoryOut]:
    posts = await blog_repository.list_published(
        db, hub_id=hub_id, category=None, limit=STORY_LIMIT, offset=0
    )
    return [
        HubPageStoryOut(
            id=post.id,
            slug=post.slug,
            title=post.title,
            summary=post.summary,
            cover_url=post.cover_url,
            category=str(post.category),
            published_at=post.published_at,
        )
        for post in posts
    ]


# ---------------------------------------------------------------- endpoints


async def get_public_page(db: AsyncSession, slug: str) -> HubPageOut:
    page = await db.scalar(
        select(HubPage)
        .options(selectinload(HubPage.hub))
        .where(HubPage.slug == slugify(slug), HubPage.is_published.is_(True))
    )
    if page is None or page.hub is None:
        raise NotFoundError("This hub has no page yet.")
    hub_id = page.hub_id
    content = _content(page.content)
    upcoming, recent = await _runs(db, hub_id)
    coordinators = [
        person_out(user, full_name=True)
        for user in await _people(db, hub_id, Role.HUB_COORDINATOR, 12)
    ]
    if not coordinators:
        coordinators = [fallback_person_out(p) for p in content.coordinators_fallback]
    run_leaders = [
        person_out(user, full_name=False)
        for user in await _people(db, hub_id, Role.RUN_LEADER, RUN_LEADER_LIMIT)
    ]
    return HubPageOut(
        slug=page.slug,
        hub=_hub_out(page.hub),
        content=content,
        updated_at=page.updated_at,
        counts=await _counts(db, hub_id),
        upcoming_runs=upcoming,
        recent_runs=recent,
        coordinators=coordinators,
        run_leaders=run_leaders,
        stories=await _stories(db, hub_id),
    )


async def _hub_or_404(db: AsyncSession, hub_id: int) -> Hub:
    hub = await db.get(Hub, hub_id)
    if hub is None:
        raise NotFoundError("Hub not found.")
    return hub


def _edit_out(hub: Hub, page: HubPage | None, user: User) -> HubPageEditOut:
    return HubPageEditOut(
        hub=_hub_out(hub),
        slug=page.slug if page else slugify(hub.hub_city or hub.hub_name),
        is_published=bool(page and page.is_published),
        exists=page is not None,
        content=_content(page.content if page else None),
        updated_at=page.updated_at if page else None,
        can_change_slug=user.role in NETWORK_EDITOR_ROLES,
    )


async def get_editable_page(db: AsyncSession, hub_id: int, user: User) -> HubPageEditOut:
    if not can_edit(user, hub_id):
        raise PermissionDeniedError("Only this hub's coordinators can edit its page.")
    hub = await _hub_or_404(db, hub_id)
    page = await db.get(HubPage, hub_id)
    return _edit_out(hub, page, user)


async def save_page(
    db: AsyncSession,
    hub_id: int,
    data: HubPageWrite,
    user: User,
) -> HubPageEditOut:
    if not can_edit(user, hub_id):
        raise PermissionDeniedError("Only this hub's coordinators can edit its page.")
    hub = await _hub_or_404(db, hub_id)
    page = await db.get(HubPage, hub_id)

    slug = page.slug if page else slugify(hub.hub_city or hub.hub_name)
    if data.slug and user.role in NETWORK_EDITOR_ROLES:
        slug = data.slug
    if not slug:
        raise ConflictError("This hub needs a city before its page can be saved.")

    content = data.content.model_dump(mode="json")
    if page is None:
        page = HubPage(hub_id=hub_id, slug=slug)
        db.add(page)
    page.slug = slug
    page.content = content
    page.is_published = data.is_published
    page.updated_by_id = user.id
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ConflictError(f"Another hub already uses the address “{slug}”.") from exc
    except Exception:
        await db.rollback()
        raise
    await db.refresh(page)
    return _edit_out(hub, page, user)
