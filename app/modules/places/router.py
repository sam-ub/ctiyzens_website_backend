"""
Places module router.

Data agent users only (run leader and up):
- GET /places/search
- GET /places/{place_id}/data
"""

import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.deps import DbSession, require_role
from app.models.user import User
from app.modules.aircast_sessions.schemas import TimeOfDay
from app.modules.places import service
from app.modules.places.schemas import PlaceDataOut, PlaceOut, SessionSource
from app.modules.rbac.permissions import DATA_AGENT_ROLES

router = APIRouter(prefix="/places", tags=["places"])

AgentUser = Annotated[User, Depends(require_role(*DATA_AGENT_ROLES))]


@router.get("/search", response_model=list[PlaceOut])
async def search_places(
    db: DbSession,
    _user: AgentUser,
    q: Annotated[str, Query(min_length=2, max_length=200)],
    country: Annotated[
        str | None,
        Query(min_length=2, max_length=2, description="ISO country code, e.g. ng"),
    ] = None,
    hub_id: Annotated[int | None, Query(gt=0)] = None,
):
    """Places matching a name, likeliest first. Several results mean the
    name is ambiguous; none means OpenStreetMap doesn't know it."""
    return await service.find_places(db, q, country_code=country, hub_id=hub_id)


@router.get("/{place_id}/data", response_model=PlaceDataOut)
async def get_place_data(
    place_id: int,
    db: DbSession,
    _user: AgentUser,
    date_from: datetime.date | None = Query(
        default=None, alias="from", description="Inclusive local start date."
    ),
    date_to: datetime.date | None = Query(
        default=None, alias="to", description="Inclusive local start date."
    ),
    time_of_day: TimeOfDay | None = Query(default=None),
    source: SessionSource = Query(
        default=SessionSource.ALL,
        description="runs: organised runs only. personal: recordings outside runs.",
    ),
    sessions_limit: int = Query(default=50, ge=1, le=500),
):
    """AirBeam data inside a place: only readings inside it count, each
    session counts once, and every figure carries an evidence level."""
    return await service.place_data(
        db,
        place_id,
        date_from=date_from,
        date_to=date_to,
        time_of_day=time_of_day,
        source=source,
        sessions_limit=sessions_limit,
    )
