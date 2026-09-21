"""Authenticated feedback submission and admin-only review."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status

from app.core.deps import CurrentUser, DbSession, require_role
from app.models.user import Role, User
from app.modules.feedback import service
from app.modules.feedback.schemas import FeedbackCreate, FeedbackOut

router = APIRouter(prefix="/feedback", tags=["feedback"])

AdminUser = Annotated[User, Depends(require_role(Role.ADMIN))]


@router.post("", response_model=FeedbackOut, status_code=status.HTTP_201_CREATED)
async def create_feedback(
    data: FeedbackCreate,
    db: DbSession,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    return await service.create_feedback(db, data, current_user, background_tasks)


@router.get("", response_model=list[FeedbackOut])
async def list_feedback(
    db: DbSession,
    _admin: AdminUser,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return await service.list_feedback(db, limit=limit, offset=offset)
