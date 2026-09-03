"""
Business logic for the hubs module.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.hub import Hub
from app.modules.hubs.schemas import HubOut

PUBLISHED_STATUSES = ("publish", "published", "approved")


async def list_hubs(db: AsyncSession) -> list[HubOut]:
    result = await db.execute(
        select(Hub)
        .where(Hub.cct_status.in_(PUBLISHED_STATUSES))
        .order_by(Hub.hub_name.asc().nulls_last(), Hub.id)
    )
    return [HubOut.model_validate(hub) for hub in result.scalars().all()]
