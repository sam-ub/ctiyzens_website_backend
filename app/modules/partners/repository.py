"""Database access for the partner catalog."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Partner
from app.modules.partners.schemas import PartnerCreate, PartnerUpdate


async def list_partners(db: AsyncSession) -> list[Partner]:
    result = await db.execute(select(Partner).order_by(Partner.name, Partner.id))
    return list(result.scalars().all())


async def get_partner(db: AsyncSession, partner_id: int) -> Partner | None:
    return await db.get(Partner, partner_id)


async def create_partner(db: AsyncSession, data: PartnerCreate) -> Partner:
    partner = Partner(
        name=data.name,
        website_url=data.website_url,
        logo_url=data.logo_url,
    )
    db.add(partner)
    await db.flush()
    return partner


async def update_partner(partner: Partner, data: PartnerUpdate) -> Partner:
    if "name" in data.model_fields_set and data.name is not None:
        partner.name = data.name
    if "website_url" in data.model_fields_set:
        partner.website_url = data.website_url
    if "logo_url" in data.model_fields_set and data.logo_url is not None:
        partner.logo_url = data.logo_url
    return partner
