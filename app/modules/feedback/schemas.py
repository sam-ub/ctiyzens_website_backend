"""Request and response contracts for user feedback."""

import datetime

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class FeedbackCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=10_000)
    picture_url: HttpUrl | None = None


class FeedbackOut(BaseModel):
    id: int
    user_id: int
    user_name: str
    user_email: str
    title: str
    description: str
    picture_url: str | None
    created_at: datetime.datetime
