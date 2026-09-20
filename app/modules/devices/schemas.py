"""Request and response contracts for Airbeam device management."""

import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.aircast import DeviceCondition, DeviceReportStatus

SENSOR_ID_PATTERN = r"^Airbeam[^:]+:[A-Za-z0-9]{10,12}$"
SENSOR_ID_EXAMPLE = "AirbeamMini:XXXXXXXXXX"
_SENSOR_ID_RE = re.compile(SENSOR_ID_PATTERN, re.IGNORECASE)


class StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DeviceCreate(StrictSchema):
    sensor_package_name: str = Field(min_length=1, max_length=255)
    hub_id: int | None = Field(default=None, ge=1)
    device_condition: DeviceCondition = DeviceCondition.WORKING

    @field_validator("sensor_package_name")
    @classmethod
    def validate_sensor_id(cls, value: str) -> str:
        if not _SENSOR_ID_RE.fullmatch(value):
            raise ValueError(
                "Sensor ID must start with Airbeam, then a model name, a colon, "
                "and 10-12 letters or numbers with no spaces. "
                f"Example: {SENSOR_ID_EXAMPLE}."
            )
        return value


class DeviceUpdate(StrictSchema):
    hub_id: int | None = Field(default=None, ge=1)
    device_condition: DeviceCondition | None = None


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sensor_package_name: str
    city: str | None
    hub_id: int | None
    hub_name: str | None = None
    device_condition: DeviceCondition
    created_at: datetime | None
    updated_at: datetime | None


class DeviceReportCreate(StrictSchema):
    issue_details: str = Field(min_length=3, max_length=10_000)
    picture_url: str | None = Field(default=None, max_length=2048)


class DeviceReportUpdate(StrictSchema):
    status: DeviceReportStatus
    resolution_notes: str | None = Field(default=None, max_length=10_000)


class DeviceReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    device_sensor_package_name: str
    device_id: int | None = None
    hub_id: int | None = None
    hub_name: str | None = None
    reporter_id: int
    reporter_name: str | None = None
    issue_details: str
    picture_url: str | None
    status: DeviceReportStatus
    resolution_notes: str | None
    reported_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
