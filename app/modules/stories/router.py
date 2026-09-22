"""Public gallery reads and authenticated instant story publication."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.core.deps import CurrentUser, DbSession
from app.core.exceptions import NotFoundError
from app.modules.stories import repository, service
from app.modules.stories.schemas import StoryCreate, StoryOut

router = APIRouter(prefix="/stories", tags=["stories"])


@router.get("", response_model=list[StoryOut])
async def list_stories(
    request: Request,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=24)] = 12,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    stories = await repository.list_published(db, limit=limit, offset=offset)
    return [service.serialize_story(story, request) for story in stories]


@router.get("/mine", response_model=list[StoryOut])
async def my_stories(request: Request, db: DbSession, current_user: CurrentUser):
    stories = await repository.list_mine(db, current_user.id)
    return [service.serialize_story(story, request) for story in stories]


@router.post("", response_model=StoryOut, status_code=status.HTTP_201_CREATED)
async def submit_story(
    data: StoryCreate,
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
):
    story = await service.create_story(db, data, current_user)
    return service.serialize_story(story, request)


@router.get("/{slug}", response_model=StoryOut)
async def get_story(slug: str, request: Request, db: DbSession):
    story = await repository.get_published(db, slug)
    if story is None:
        raise NotFoundError("Story not found.")
    return service.serialize_story(story, request)
