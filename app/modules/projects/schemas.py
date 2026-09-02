"""Request and response contracts for projects."""

from __future__ import annotations

from datetime import date as Date
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.project import ProjectStageStatus, ProjectStatus


class StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ActivationStatus(StrEnum):
    DRAFT = "draft"
    PENDING = "pending"
    PUBLISH = "publish"
    PUBLISHED = "published"
    APPROVED = "approved"
    CHANGES = "changes"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class StagePictureCreate(StrictSchema):
    url: str = Field(min_length=1, max_length=2048)
    alt_text: str | None = Field(default=None, max_length=255)
    caption: str | None = Field(default=None, max_length=2000)


class ProjectStageCreate(StrictSchema):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10_000)
    status: ProjectStageStatus = ProjectStageStatus.UPCOMING
    start_date: Date | None = None
    end_date: Date | None = None
    pictures: list[StagePictureCreate] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def validate_period(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("stage end_date must be on or after start_date")
        return self


class ProjectPartnerCreate(StrictSchema):
    name: str = Field(min_length=1, max_length=255)
    role: str | None = Field(default=None, max_length=255)
    website_url: str | None = Field(default=None, max_length=2048)
    logo_url: str | None = Field(default=None, max_length=2048)


class ProjectActivationCreate(StrictSchema):
    """A lightweight run created with the project.

    The normal run form can fill in route, distance, time, and addresses
    later. Project creation only needs the activation identity, status, and
    optional scheduling/location context.
    """

    name: str = Field(min_length=1, max_length=255)
    hub_id: int | None = Field(default=None, ge=1)
    description: str | None = Field(default=None, max_length=10_000)
    date: Date | None = None
    location: str | None = Field(default=None, max_length=500)


class ProjectCreate(StrictSchema):
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=50_000)
    start_date: Date
    end_date: Date
    status: ProjectStatus
    hub_ids: list[int] = Field(min_length=1, max_length=50)
    stages: list[ProjectStageCreate] = Field(min_length=1, max_length=100)
    activations: list[ProjectActivationCreate] = Field(min_length=1, max_length=100)
    partners: list[ProjectPartnerCreate] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def validate_project(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if len(set(self.hub_ids)) != len(self.hub_ids):
            raise ValueError("hub_ids must not contain duplicates")

        activation_names = [
            activation.name.casefold() for activation in self.activations
        ]
        if len(set(activation_names)) != len(activation_names):
            raise ValueError("activation names must be unique within a project")

        project_hubs = set(self.hub_ids)
        for activation in self.activations:
            if activation.hub_id is not None and activation.hub_id not in project_hubs:
                raise ValueError(
                    f"activation hub_id {activation.hub_id} is not one of the project's hubs"
                )
            if len(project_hubs) > 1 and activation.hub_id is None:
                raise ValueError(
                    "each activation must specify hub_id when a project has multiple hubs"
                )
            if (
                activation.date
                and not self.start_date <= activation.date <= self.end_date
            ):
                raise ValueError(
                    f"activation '{activation.name}' date must fall within the project period"
                )

        for stage in self.stages:
            if stage.start_date and stage.start_date < self.start_date:
                raise ValueError(f"stage '{stage.name}' starts before the project")
            if stage.end_date and stage.end_date > self.end_date:
                raise ValueError(f"stage '{stage.name}' ends after the project")
        return self


class HubReferenceOut(BaseModel):
    id: int
    name: str | None
    city: str | None
    country: str | None


class StagePictureOut(BaseModel):
    id: int
    url: str
    alt_text: str | None
    caption: str | None
    position: int


class ProjectStageOut(BaseModel):
    id: int
    name: str
    description: str | None
    position: int
    status: ProjectStageStatus
    start_date: Date | None
    end_date: Date | None
    pictures: list[StagePictureOut]


class ProjectPartnerOut(BaseModel):
    id: int
    name: str
    role: str | None
    website_url: str | None
    logo_url: str | None


class ProjectActivationOut(BaseModel):
    id: int
    name: str
    description: str | None
    status: ActivationStatus
    hub_id: int | None
    date: Date | None
    location: str | None


class ProjectOut(BaseModel):
    id: int
    name: str
    description: str
    start_date: Date
    end_date: Date
    status: ProjectStatus
    created_by_id: int
    created_at: datetime
    updated_at: datetime
    hubs: list[HubReferenceOut]
    stages: list[ProjectStageOut]
    activations: list[ProjectActivationOut]
    partners: list[ProjectPartnerOut]
