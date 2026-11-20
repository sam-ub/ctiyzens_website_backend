"""
Hubs module router — hub_supervisor / hub_coordinator scoped endpoints.

Endpoints (planned):
- GET/POST   /hubs
- GET/PATCH  /hubs/{hub_id}
- GET/POST   /hubs/{hub_id}/members

Hub pages (see app.modules.hubs.pages):
- GET  /hubs/pages/{slug}   public page: coordinators' content + live data
- GET  /hubs/{hub_id}/page  editor view, also when unpublished
- PUT  /hubs/{hub_id}/page  save; the hub's coordinators, supervisors, admins
"""
from fastapi import APIRouter, status

from app.core.deps import CurrentUser, DbSession, OptionalCurrentUser
from app.modules.hubs import pages, service
from app.modules.hubs.schemas import (
    HubCreate,
    HubOut,
    HubPageEditOut,
    HubPageOut,
    HubPageWrite,
    NetworkSummaryOut,
    PublicImpactOut,
)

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


@router.get("/pages/{slug}", response_model=HubPageOut)
async def get_hub_page(slug: str, db: DbSession):
    return await pages.get_public_page(db, slug)


@router.get("/{hub_id}/page", response_model=HubPageEditOut)
async def get_hub_page_for_editing(hub_id: int, db: DbSession, current_user: CurrentUser):
    return await pages.get_editable_page(db, hub_id, current_user)


@router.put("/{hub_id}/page", response_model=HubPageEditOut)
async def save_hub_page(
    hub_id: int,
    data: HubPageWrite,
    db: DbSession,
    current_user: CurrentUser,
):
    return await pages.save_page(db, hub_id, data, current_user)
