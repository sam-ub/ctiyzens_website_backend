"""Database access for blog posts."""

from __future__ import annotations

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.blog import BlogPost, BlogStatus
from app.models.run import Run
from app.modules.runs import repository as runs_repository

POST_LOAD_OPTIONS = (
    selectinload(BlogPost.author),
    selectinload(BlogPost.reviewer),
    selectinload(BlogPost.hub),
    selectinload(BlogPost.run),
)


def _posts():
    # populate_existing so a reload after commit picks up server-set columns
    # (updated_at) on rows the session already holds.
    return (
        select(BlogPost)
        .options(*POST_LOAD_OPTIONS)
        .execution_options(populate_existing=True)
    )


async def get_post(db: AsyncSession, post_id: int) -> BlogPost | None:
    result = await db.execute(_posts().where(BlogPost.id == post_id))
    return result.scalar_one_or_none()


async def get_published_by_slug(db: AsyncSession, slug: str) -> BlogPost | None:
    result = await db.execute(
        _posts().where(BlogPost.slug == slug, BlogPost.status == BlogStatus.PUBLISHED.value)
    )
    return result.scalar_one_or_none()


async def list_published(
    db: AsyncSession,
    *,
    hub_id: int | None,
    category: str | None,
    limit: int,
    offset: int,
) -> list[BlogPost]:
    query = _posts().where(BlogPost.status == BlogStatus.PUBLISHED.value)
    if hub_id is not None:
        query = query.where(BlogPost.hub_id == hub_id)
    if category is not None:
        query = query.where(BlogPost.category == category)
    query = query.order_by(BlogPost.published_at.desc(), BlogPost.id.desc())
    result = await db.execute(query.offset(offset).limit(limit))
    return list(result.scalars().all())


async def list_by_author(db: AsyncSession, author_id: int) -> list[BlogPost]:
    result = await db.execute(
        _posts()
        .where(BlogPost.author_id == author_id)
        .order_by(BlogPost.updated_at.desc(), BlogPost.id.desc())
    )
    return list(result.scalars().all())


async def list_review_queue(
    db: AsyncSession,
    *,
    reviewer_id: int,
    hub_id: int | None,
) -> list[BlogPost]:
    """Posts waiting for review, oldest first, minus the reviewer's own."""

    query = _posts().where(
        BlogPost.status == BlogStatus.REVIEW.value,
        or_(BlogPost.author_id.is_(None), BlogPost.author_id != reviewer_id),
    )
    if hub_id is not None:
        query = query.where(BlogPost.hub_id == hub_id)
    query = query.order_by(BlogPost.submitted_at.asc(), BlogPost.id.asc())
    return list((await db.execute(query)).scalars().all())


async def slugs_starting_with(
    db: AsyncSession,
    base: str,
    *,
    exclude_id: int | None = None,
) -> set[str]:
    """Slugs equal to ``base`` or ``base-<anything>``.

    Slugs only contain ``[a-z0-9-]``, so ``base`` has no LIKE wildcards.
    """

    query = select(BlogPost.slug).where(
        or_(BlogPost.slug == base, BlogPost.slug.like(f"{base}-%"))
    )
    if exclude_id is not None:
        query = query.where(BlogPost.id != exclude_id)
    return set((await db.scalars(query)).all())


async def run_exists(db: AsyncSession, run_id: int) -> bool:
    return await db.scalar(select(Run.id).where(Run.id == run_id)) is not None


async def participant_counts(db: AsyncSession, run_ids: list[int]) -> dict[int, int]:
    counts, _ = await runs_repository.booking_metadata(db, run_ids)
    return counts


async def increment_reads(db: AsyncSession, post_id: int) -> bool:
    """Count one read of a published post. Leaves updated_at alone."""

    result = await db.execute(
        update(BlogPost)
        .where(BlogPost.id == post_id, BlogPost.status == BlogStatus.PUBLISHED.value)
        .values(read_count=BlogPost.read_count + 1, updated_at=BlogPost.updated_at)
    )
    return bool(result.rowcount)


async def clear_featured(db: AsyncSession, *, except_id: int) -> None:
    # Skips the post being featured: its in-session state must stay in step.
    await db.execute(
        update(BlogPost)
        .where(BlogPost.featured.is_(True), BlogPost.id != except_id)
        .values(featured=False, updated_at=BlogPost.updated_at)
    )
