"""Role-scoped Airbeam inventory and fault-report operations."""

from datetime import UTC, datetime

from fastapi import BackgroundTasks
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError
from app.models.aircast import (
    AircastDevice,
    AircastDeviceReport,
    DeviceCondition,
    DeviceReportStatus,
)
from app.models.hub import Hub
from app.models.user import Role, User
from app.modules.devices.schemas import (
    DeviceCreate,
    DeviceOut,
    DeviceReportCreate,
    DeviceReportOut,
    DeviceReportUpdate,
    DeviceUpdate,
)
from app.modules.notifications import service as notification_service
from app.modules.rbac.permissions import (
    DEVICE_NETWORK_MANAGER_ROLES,
    DEVICE_STAFF_ROLES,
)


def _require_device_role(user: User) -> None:
    if user.role not in DEVICE_STAFF_ROLES:
        raise PermissionDeniedError(
            "Only device-management staff can access Airbeam devices."
        )


def _require_network_role(user: User) -> None:
    if user.role not in DEVICE_NETWORK_MANAGER_ROLES:
        raise PermissionDeniedError(
            "Only hub supervisors and admins can perform this action."
        )


def _coordinator_hub_id(user: User) -> int:
    if user.hub_id is None:
        raise PermissionDeniedError("Your account must be assigned to a hub first.")
    return user.hub_id


async def _require_hub(db: AsyncSession, hub_id: int) -> Hub:
    hub = await db.get(Hub, hub_id)
    if hub is None:
        raise NotFoundError(f"Hub {hub_id} was not found.")
    return hub


def _device_out(device: AircastDevice) -> DeviceOut:
    return DeviceOut(
        id=device.id,
        sensor_package_name=device.sensor_package_name,
        city=device.city,
        hub_id=device.hub_id,
        hub_name=device.hub.hub_name if device.hub else None,
        device_condition=device.device_condition,
        created_at=device.created_at,
        updated_at=device.updated_at,
    )


def _report_out(report: AircastDeviceReport) -> DeviceReportOut:
    device = report.device
    reporter = report.reporter
    return DeviceReportOut(
        id=report.id,
        device_sensor_package_name=report.device_sensor_package_name,
        device_id=device.id if device else None,
        hub_id=device.hub_id if device else None,
        hub_name=device.hub.hub_name if device and device.hub else None,
        reporter_id=report.reporter_id,
        reporter_name=(
            f"{reporter.first_name} {reporter.last_name}".strip() if reporter else None
        ),
        issue_details=report.issue_details,
        picture_url=report.picture_url,
        status=report.status,
        resolution_notes=report.resolution_notes,
        reported_at=report.reported_at,
        updated_at=report.updated_at,
        resolved_at=report.resolved_at,
    )


async def list_devices(
    db: AsyncSession,
    user: User,
    *,
    hub_id: int | None,
    condition: DeviceCondition | None,
    search: str | None,
) -> list[DeviceOut]:
    _require_device_role(user)
    query = select(AircastDevice).options(selectinload(AircastDevice.hub))
    if user.role == Role.HUB_COORDINATOR:
        query = query.where(AircastDevice.hub_id == _coordinator_hub_id(user))
    elif hub_id is not None:
        query = query.where(AircastDevice.hub_id == hub_id)
    if condition is not None:
        query = query.where(AircastDevice.device_condition == condition)
    if search:
        term = f"%{search.strip()}%"
        query = query.where(
            or_(
                AircastDevice.sensor_package_name.ilike(term),
                AircastDevice.city.ilike(term),
            )
        )
    devices = (
        await db.scalars(query.order_by(AircastDevice.sensor_package_name))
    ).all()
    return [_device_out(device) for device in devices]


async def create_device(
    db: AsyncSession,
    data: DeviceCreate,
    user: User,
) -> DeviceOut:
    _require_device_role(user)
    hub_id = (
        _coordinator_hub_id(user) if user.role == Role.HUB_COORDINATOR else data.hub_id
    )
    if hub_id is None:
        raise NotFoundError("Choose a hub for the new device.")
    hub = await _require_hub(db, hub_id)
    existing = await db.scalar(
        select(AircastDevice.sensor_package_name).where(
            func.lower(AircastDevice.sensor_package_name)
            == data.sensor_package_name.casefold()
        )
    )
    if existing is not None:
        raise ConflictError("This sensor ID has already been added to a hub.")

    next_id = await db.scalar(select(func.coalesce(func.max(AircastDevice.id), 0) + 1))
    device = AircastDevice(
        id=next_id or 1,
        sensor_package_name=data.sensor_package_name,
        city=hub.hub_city,
        hub_id=hub_id,
        device_condition=data.device_condition,
    )
    db.add(device)
    await db.commit()
    await db.refresh(device)
    device.hub = hub
    return _device_out(device)


async def update_device(
    db: AsyncSession,
    sensor_package_name: str,
    data: DeviceUpdate,
    user: User,
) -> DeviceOut:
    _require_network_role(user)
    device = await db.scalar(
        select(AircastDevice)
        .where(AircastDevice.sensor_package_name == sensor_package_name)
        .options(selectinload(AircastDevice.hub))
    )
    if device is None:
        raise NotFoundError("Airbeam device was not found.")
    if not data.model_fields_set:
        return _device_out(device)
    if "hub_id" in data.model_fields_set:
        if data.hub_id is not None:
            await _require_hub(db, data.hub_id)
        device.hub_id = data.hub_id
    if data.device_condition is not None:
        device.device_condition = data.device_condition
    await db.commit()
    await db.refresh(device, ["hub", "updated_at"])
    return _device_out(device)


async def create_report(
    db: AsyncSession,
    sensor_package_name: str,
    data: DeviceReportCreate,
    user: User,
    background_tasks: BackgroundTasks | None = None,
) -> DeviceReportOut:
    _require_device_role(user)
    device = await db.scalar(
        select(AircastDevice)
        .where(AircastDevice.sensor_package_name == sensor_package_name)
        .options(selectinload(AircastDevice.hub))
    )
    if device is None:
        raise NotFoundError("Airbeam device was not found.")
    if user.role == Role.HUB_COORDINATOR and device.hub_id != _coordinator_hub_id(user):
        raise PermissionDeniedError("You can only report devices assigned to your hub.")

    report = AircastDeviceReport(
        device_sensor_package_name=device.sensor_package_name,
        reporter_id=user.id,
        issue_details=data.issue_details,
        picture_url=data.picture_url,
        status=DeviceReportStatus.OPEN,
    )
    device.device_condition = DeviceCondition.FAULTY
    db.add(report)
    await db.commit()
    report = await db.scalar(
        select(AircastDeviceReport)
        .where(AircastDeviceReport.id == report.id)
        .options(
            selectinload(AircastDeviceReport.device).selectinload(AircastDevice.hub),
            selectinload(AircastDeviceReport.reporter),
        )
    )
    recipients = await notification_service.users_with_roles(
        db,
        {Role.HUB_SUPERVISOR, Role.ADMIN},
    )
    await notification_service.deliver(
        db,
        recipients,
        notification_type="device_fault_reported",
        title=f"Airbeam fault reported: {device.sensor_package_name}",
        body=(
            f"{user.first_name} {user.last_name} reported a fault for "
            f"{device.sensor_package_name} at "
            f"{device.hub.hub_name if device.hub else 'an unassigned hub'}."
        ),
        href="/dashboard/devices",
        background_tasks=background_tasks,
        exclude_user_id=user.id,
    )
    return _report_out(report)


async def list_reports(
    db: AsyncSession,
    user: User,
    *,
    status: DeviceReportStatus | None,
    hub_id: int | None,
    sort_by: str,
    descending: bool,
) -> list[DeviceReportOut]:
    _require_device_role(user)
    query = select(AircastDeviceReport).options(
        selectinload(AircastDeviceReport.device).selectinload(AircastDevice.hub),
        selectinload(AircastDeviceReport.reporter),
    )
    if user.role == Role.HUB_COORDINATOR:
        query = query.where(AircastDeviceReport.reporter_id == user.id)
    elif hub_id is not None:
        query = query.join(AircastDeviceReport.device).where(
            AircastDevice.hub_id == hub_id
        )
    if status is not None:
        query = query.where(AircastDeviceReport.status == status)
    sort_columns = {
        "reported_at": AircastDeviceReport.reported_at,
        "updated_at": AircastDeviceReport.updated_at,
        "status": AircastDeviceReport.status,
        "device": AircastDeviceReport.device_sensor_package_name,
    }
    order_column = sort_columns[sort_by]
    query = query.order_by(order_column.desc() if descending else order_column.asc())
    reports = (await db.scalars(query)).all()
    return [_report_out(report) for report in reports]


async def update_report(
    db: AsyncSession,
    report_id: int,
    data: DeviceReportUpdate,
    user: User,
) -> DeviceReportOut:
    _require_network_role(user)
    report = await db.scalar(
        select(AircastDeviceReport)
        .where(AircastDeviceReport.id == report_id)
        .options(
            selectinload(AircastDeviceReport.device).selectinload(AircastDevice.hub),
            selectinload(AircastDeviceReport.reporter),
        )
    )
    if report is None:
        raise NotFoundError("Device report was not found.")
    report.status = data.status
    report.resolution_notes = data.resolution_notes
    report.resolved_at = (
        datetime.now(UTC) if data.status == DeviceReportStatus.RESOLVED else None
    )
    if data.status == DeviceReportStatus.RESOLVED:
        other_unresolved_report = await db.scalar(
            select(AircastDeviceReport.id)
            .where(
                AircastDeviceReport.device_sensor_package_name
                == report.device_sensor_package_name,
                AircastDeviceReport.id != report.id,
                AircastDeviceReport.status != DeviceReportStatus.RESOLVED,
            )
            .limit(1)
        )
        if other_unresolved_report is None:
            report.device.device_condition = DeviceCondition.WORKING
    else:
        report.device.device_condition = DeviceCondition.FAULTY
    await db.commit()
    await db.refresh(report, ["updated_at"])
    return _report_out(report)
