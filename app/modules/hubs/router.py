"""
Hubs module router — hub_supervisor / hub_coordinator scoped endpoints.

Endpoints (planned):
- GET/POST   /hubs
- GET/PATCH  /hubs/{hub_id}
- GET/POST   /hubs/{hub_id}/members
"""
from fastapi import APIRouter, status

from app.core.deps import CurrentUser, DbSession, OptionalCurrentUser
from app.modules.hubs import service
from app.modules.hubs.schemas import HubCreate, HubOut, NetworkSummaryOut, PublicImpactOut

router = APIRouter(prefix="/hubs", tags=["hubs"])


@router.get("", response_model=list[HubOut])
async def list_hubs(db: DbSession, current_user: OptionalCurrentUser):
    return await service.list_hubs(db, current_user)


@router.get("/network-summary", response_model=NetworkSummaryOut)
async def network_summary(db: DbSession, current_user: CurrentUser):
    return await service.network_summary(db, current_user)


@router.get("/impact", response_model=PublicImpactOut)
async def public_impact(db: DbSession):
    return await service.public_impact(db)


@router.post("", response_model=HubOut, status_code=status.HTTP_201_CREATED)
async def create_hub(
    data: HubCreate,
    db: DbSession,
    current_user: CurrentUser,
):
    return await service.create_hub(db, data, current_user)
