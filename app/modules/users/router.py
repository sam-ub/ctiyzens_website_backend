"""
Users module router.

Endpoints:
- GET /users
- GET /users/summary
- PATCH /users/me
- GET /users/me/stats
"""
from fastapi import APIRouter, Query

from app.core.deps import CurrentUser, DbSession
from app.models.user import Role
from app.modules.auth.schemas import UserOut
from app.modules.users import service
from app.modules.users.schemas import (
    AssignHubRequest,
    PeopleSummaryOut,
    UserListItem,
    UserStatsOut,
)

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[UserListItem])
async def list_users(
    db: DbSession,
    current_user: CurrentUser,
    q: str | None = Query(default=None, min_length=1, max_length=255),
    hub_id: int | None = Query(default=None, gt=0),
    role: Role | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    return await service.list_users(
        db,
        current_user,
        query=q,
        hub_id=hub_id,
        role=role,
        limit=limit,
        offset=offset,
    )


@router.get("/summary", response_model=PeopleSummaryOut)
async def people_summary(
    db: DbSession,
    current_user: CurrentUser,
    hub_id: int | None = Query(default=None, gt=0),
):
    return await service.get_people_summary(
        db,
        current_user,
        hub_id=hub_id,
    )


@router.patch("/me", response_model=UserOut)
async def assign_own_hub(
    data: AssignHubRequest,
    db: DbSession,
    current_user: CurrentUser,
):
    return await service.assign_own_hub(db, current_user, data.hub_id)


@router.get("/me/stats", response_model=UserStatsOut)
async def me_stats(db: DbSession, current_user: CurrentUser):
    return await service.get_me_stats(db, current_user)
