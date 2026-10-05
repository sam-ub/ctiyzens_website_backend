"""Request and response contracts for the shared partner catalog."""

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PartnerCreate(StrictSchema):
    name: str = Field(min_length=1, max_length=255)
    website_url: str | None = Field(default=None, max_length=2048)
    logo_url: str = Field(min_length=1, max_length=2048)


class PartnerUpdate(StrictSchema):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    website_url: str | None = Field(default=None, max_length=2048)
    logo_url: str | None = Field(default=None, min_length=1, max_length=2048)

    @model_validator(mode="after")
    def require_a_change(self):
        if not self.model_fields_set:
            raise ValueError("Provide a name, website or logo to update.")
        return self


class PartnerOut(BaseModel):
    id: int
    name: str
    website_url: str | None
    logo_url: str | None
