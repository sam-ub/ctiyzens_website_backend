"""
Pydantic schemas for the runs module.
"""
import datetime

from pydantic import BaseModel, ConfigDict, Field


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    run_name: str | None
    run_description: str | None
    run_distance: float | None
    date: datetime.date | None
    starting_time: datetime.time | None
    city: str | None
    country: str | None
    starting_address: str | None
    end_address: str | None
    route: str | None
    hub_ref_id: int | None
    organiser_id: int | None
    cct_status: str | None


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sensor_package_name: str
    city: str | None
    hub_id: int | None


class ReadingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    time: datetime.datetime
    latitude: float | None
    longitude: float | None
    pm2_5: float | None
    pm10: float | None
    pm1: float | None
    rh: float | None
    f: float | None
    pm2_5_airquality: str | None


class SessionReadingsOut(BaseModel):
    id: int
    title: str | None
    start_time_local: datetime.datetime | None
    end_time_local: datetime.datetime | None
    city: str | None
    sensor_package_name: str | None
    sensor_name: str | None
    measurements_count: int | None
    pm2_5_average_value: float | None
    pm10_average_value: float | None
    pm1_average_value: float | None
    device: DeviceOut | None
    readings: list[ReadingOut]


class RunReadingsOut(BaseModel):
    run_id: int
    sessions: list[SessionReadingsOut]
    readings_total: int
    limit: int
    offset: int = Field(ge=0)
