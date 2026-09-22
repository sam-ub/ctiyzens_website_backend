"""Immediate publication for photo-first Lived Experience stories."""

import datetime
import secrets

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, NotFoundError
from app.models.story import Story, StoryPhoto
from app.models.user import User
from app.modules.media.s3 import validate_story_image_key
from app.modules.runs.slugs import slug_base
from app.modules.stories import repository
from app.modules.stories.schemas import StoryCreate, StoryOut, StoryPhotoOut


def serialize_story(story: Story, request: Request) -> StoryOut:
    return StoryOut(
        id=story.id,
        slug=story.slug,
        title=story.title,
        body=story.body,
        location=story.location,
        author_name=f"{story.author.first_name} {story.author.last_name}".strip(),
        status=story.status,
        created_at=story.created_at,
        published_at=story.published_at,
        photos=[
            StoryPhotoOut(
                id=photo.id,
                url=str(request.url_for("get_story_image", object_key=photo.object_key)),
                alt_text=photo.alt_text,
                caption=photo.caption,
                position=photo.position,
            )
            for photo in story.photos
        ],
    )


async def create_story(db: AsyncSession, data: StoryCreate, author: User) -> Story:
    for photo in data.photos:
        try:
            validate_story_image_key(photo.object_key, author_id=author.id)
        except ValueError as exc:
            raise AppError("Upload each photo to your own Lived Experience gallery first.") from exc

    base = slug_base(data.title)
    story = Story(
        slug=f"{('story' if base == 'run' else base)[:120]}-{secrets.token_hex(4)}",
        title=data.title,
        body=data.body,
        location=data.location,
        author=author,
        status="published",
        published_at=datetime.datetime.now(datetime.UTC),
        photo_consent_confirmed_at=datetime.datetime.now(datetime.UTC),
        photos=[
            StoryPhoto(
                object_key=photo.object_key,
                alt_text=photo.alt_text,
                caption=photo.caption,
                position=index,
            )
            for index, photo in enumerate(data.photos, start=1)
        ],
    )
    db.add(story)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    created = await repository.get_by_id(db, story.id)
    if created is None:
        raise NotFoundError("Story was created but could not be reloaded.")
    return created

