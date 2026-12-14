"""Request and response contracts for hub insight briefs."""

import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.media.schemas import MAX_INSIGHT_BRIEF_BYTES


class StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class InsightBriefPresign(StrictSchema):
    hub_id: int = Field(ge=1)
    file_name: str = Field(min_length=1, max_length=255)
    content_type: Literal["application/pdf"]
    size_bytes: int = Field(ge=1, le=MAX_INSIGHT_BRIEF_BYTES)


class InsightBriefCreate(StrictSchema):
    hub_id: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=255)
    object_key: str = Field(min_length=1, max_length=1024)
    file_name: str = Field(min_length=1, max_length=255)


class InsightBriefUpdate(StrictSchema):
    title: str = Field(min_length=1, max_length=255)


class InsightBriefOut(BaseModel):
    id: int
    hub_id: int
    hub_name: str | None
    title: str
    file_name: str
    file_size: int
    created_at: datetime.datetime
