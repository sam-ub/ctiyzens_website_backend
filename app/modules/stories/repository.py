"""Data access for public and authored stories."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.models.story import Story

LOAD_STORY = (joinedload(Story.author), selectinload(Story.photos))


async def list_published(db: AsyncSession, *, limit: int, offset: int) -> list[Story]:
    result = await db.execute(
        select(Story)
        .options(*LOAD_STORY)
        .where(Story.status == "published")
        .order_by(Story.published_at.desc(), Story.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars().all())


async def get_published(db: AsyncSession, slug: str) -> Story | None:
    result = await db.execute(
        select(Story)
        .options(*LOAD_STORY)
        .where(Story.slug == slug, Story.status == "published")
    )
    return result.scalar_one_or_none()


async def list_mine(db: AsyncSession, author_id: int) -> list[Story]:
    result = await db.execute(
        select(Story)
        .options(*LOAD_STORY)
        .where(Story.author_id == author_id)
        .order_by(Story.created_at.desc(), Story.id.desc())
    )
    return list(result.scalars().all())


async def get_by_id(db: AsyncSession, story_id: int) -> Story | None:
    result = await db.execute(
        select(Story).options(*LOAD_STORY).where(Story.id == story_id)
    )
    return result.scalar_one_or_none()
