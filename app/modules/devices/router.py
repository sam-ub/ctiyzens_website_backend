"""Airbeam inventory and fault-report endpoints."""

from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Query, status

from app.core.deps import CurrentUser, DbSession
from app.models.aircast import DeviceCondition, DeviceReportStatus
from app.modules.devices import service
from app.modules.devices.schemas import (
    DeviceCreate,
    DeviceOut,
    DeviceReportCreate,
    DeviceReportOut,
    DeviceReportUpdate,
    DeviceUpdate,
)

router = APIRouter(prefix="/devices", tags=["devices"])


@router.get("", response_model=list[DeviceOut])
async def list_devices(
    db: DbSession,
    current_user: CurrentUser,
    hub_id: int | None = Query(default=None, ge=1),
    condition: DeviceCondition | None = None,
    search: str | None = Query(default=None, min_length=1, max_length=255),
):
    return await service.list_devices(
        db,
        current_user,
        hub_id=hub_id,
        condition=condition,
        search=search,
    )


@router.post("", response_model=DeviceOut, status_code=status.HTTP_201_CREATED)
async def create_device(
    data: DeviceCreate,
    db: DbSession,
    current_user: CurrentUser,
):
    return await service.create_device(db, data, current_user)


@router.get("/reports", response_model=list[DeviceReportOut])
async def list_reports(
    db: DbSession,
    current_user: CurrentUser,
    report_status: Annotated[
        DeviceReportStatus | None,
        Query(alias="status"),
    ] = None,
    hub_id: int | None = Query(default=None, ge=1),
    sort_by: Literal["reported_at", "updated_at", "status", "device"] = "reported_at",
    descending: bool = True,
):
    return await service.list_reports(
        db,
        current_user,
        status=report_status,
        hub_id=hub_id,
        sort_by=sort_by,
        descending=descending,
    )


@router.patch("/reports/{report_id}", response_model=DeviceReportOut)
async def update_report(
    report_id: int,
    data: DeviceReportUpdate,
    db: DbSession,
    current_user: CurrentUser,
):
    return await service.update_report(db, report_id, data, current_user)


@router.patch("/{sensor_package_name}", response_model=DeviceOut)
async def update_device(
    sensor_package_name: str,
    data: DeviceUpdate,
    db: DbSession,
    current_user: CurrentUser,
):
    return await service.update_device(
        db,
        sensor_package_name,
        data,
        current_user,
    )


@router.post(
    "/{sensor_package_name}/reports",
    response_model=DeviceReportOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_report(
    sensor_package_name: str,
    data: DeviceReportCreate,
    db: DbSession,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    return await service.create_report(
        db,
        sensor_package_name,
        data,
        current_user,
        background_tasks,
    )
