"""Partner catalog business logic."""

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.project import Partner, ProjectPartner
from app.modules.media.s3 import public_partner_media_url
from app.modules.partners import repository
from app.modules.partners.schemas import PartnerCreate, PartnerOut, PartnerUpdate


def _partner_out(partner: Partner) -> PartnerOut:
    return PartnerOut(
        id=partner.id,
        name=partner.name,
        website_url=partner.website_url,
        logo_url=public_partner_media_url(partner.logo_url),
    )


async def list_partners(db: AsyncSession) -> list[PartnerOut]:
    partners = await repository.list_partners(db)
    return [_partner_out(partner) for partner in partners]


async def create_partner(db: AsyncSession, data: PartnerCreate) -> PartnerOut:
    try:
        partner = await repository.create_partner(db, data)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    await db.refresh(partner)
    return _partner_out(partner)


async def update_partner(
    db: AsyncSession,
    partner_id: int,
    data: PartnerUpdate,
) -> PartnerOut:
    partner = await repository.get_partner(db, partner_id)
    if partner is None:
        raise NotFoundError("Partner not found.")
    try:
        await repository.update_partner(partner, data)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    await db.refresh(partner)
    return _partner_out(partner)


async def delete_partner(db: AsyncSession, partner_id: int) -> None:
    partner = await repository.get_partner(db, partner_id)
    if partner is None:
        raise NotFoundError("Partner not found.")
    try:
        await db.execute(delete(ProjectPartner).where(ProjectPartner.partner_id == partner_id))
        await db.delete(partner)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
