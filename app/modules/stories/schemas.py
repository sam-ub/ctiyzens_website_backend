"""Public story and author submission contracts."""

import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StoryPhotoCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    object_key: str = Field(min_length=1, max_length=512)
    alt_text: str = Field(min_length=3, max_length=240)
    caption: str | None = Field(default=None, max_length=240)


class StoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=5, max_length=120)
    body: str = Field(min_length=20, max_length=1200)
    location: str | None = Field(default=None, max_length=120)
    photo_consent_confirmed: Literal[True]
    photos: list[StoryPhotoCreate] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def unique_photos(self) -> "StoryCreate":
        keys = [photo.object_key for photo in self.photos]
        if len(keys) != len(set(keys)):
            raise ValueError("A photo may only appear once in a story.")
        return self


class StoryPhotoOut(BaseModel):
    id: int
    url: str
    alt_text: str
    caption: str | None
    position: int


class StoryOut(BaseModel):
    id: int
    slug: str
    title: str
    body: str
    location: str | None
    author_name: str
    status: Literal["pending", "published", "rejected"]
    created_at: datetime.datetime
    published_at: datetime.datetime | None
    photos: list[StoryPhotoOut]

