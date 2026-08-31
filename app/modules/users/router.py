"""
Users module router.

Endpoints:
- GET /users/me/stats
"""
from fastapi import APIRouter

from app.core.deps import CurrentUser, DbSession
from app.modules.users import service
from app.modules.users.schemas import UserStatsOut

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me/stats", response_model=UserStatsOut)
async def me_stats(db: DbSession, current_user: CurrentUser):
    return await service.get_me_stats(db, current_user)
