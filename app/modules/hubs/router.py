"""
Hubs module router — hub_supervisor / hub_coordinator scoped endpoints.

Endpoints (planned):
- GET/POST   /hubs
- GET/PATCH  /hubs/{hub_id}
- GET/POST   /hubs/{hub_id}/members
"""
from fastapi import APIRouter

from app.core.deps import DbSession
from app.modules.hubs import service
from app.modules.hubs.schemas import HubOut

router = APIRouter(prefix="/hubs", tags=["hubs"])


@router.get("", response_model=list[HubOut])
async def list_hubs(db: DbSession):
    return await service.list_hubs(db)
