"""The training day's Shared Reflections wheel.

Saving and the score summary are public (no login). The written answers are
for admins only.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.deps import DbSession, require_role
from app.models.user import Role, User
from app.modules.training_reflections import service
from app.modules.training_reflections.schemas import (
    CLIENT_ID_PATTERN,
    ReflectionOut,
    ReflectionSave,
    ReflectionSummary,
)

router = APIRouter(prefix="/training-reflections", tags=["training-reflections"])

AdminUser = Annotated[User, Depends(require_role(Role.ADMIN))]


@router.get("/summary", response_model=ReflectionSummary)
async def get_summary(
    db: DbSession,
    client_id: Annotated[str | None, Query(pattern=CLIENT_ID_PATTERN)] = None,
):
    return await service.get_summary(db, client_id)


@router.put("", response_model=ReflectionSummary)
async def save_reflection(data: ReflectionSave, db: DbSession):
    return await service.save(db, data)


@router.get("", response_model=list[ReflectionOut])
async def list_reflections(db: DbSession, _admin: AdminUser):
    return await service.list_reflections(db)
