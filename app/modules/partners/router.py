"""Partner catalog endpoints.

Reads are public so the homepage and project form can use the same list.
Creating, updating and deleting a partner is limited to admins.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.core.deps import DbSession, require_role
from app.models.user import Role, User
from app.modules.partners import service
from app.modules.partners.schemas import PartnerCreate, PartnerOut, PartnerUpdate

router = APIRouter(prefix="/partners", tags=["partners"])

PartnerAdmin = Annotated[User, Depends(require_role(Role.ADMIN))]


@router.get("", response_model=list[PartnerOut])
async def list_partners(db: DbSession):
    return await service.list_partners(db)


@router.post("", response_model=PartnerOut, status_code=status.HTTP_201_CREATED)
async def create_partner(data: PartnerCreate, db: DbSession, _admin: PartnerAdmin):
    return await service.create_partner(db, data)


@router.patch("/{partner_id}", response_model=PartnerOut)
async def update_partner(
    partner_id: int,
    data: PartnerUpdate,
    db: DbSession,
    _admin: PartnerAdmin,
):
    return await service.update_partner(db, partner_id, data)


@router.delete("/{partner_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_partner(partner_id: int, db: DbSession, _admin: PartnerAdmin):
    await service.delete_partner(db, partner_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
