"""
Pydantic schemas for the hubs module.
"""

from pydantic import BaseModel, ConfigDict


class HubOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    hub_name: str | None
    hub_city: str | None
    country: str | None
    hub_address: str | None
    hub_image: str | None
    located_at: str | None
