import re

import pytest
from pydantic import ValidationError

from app.models.aircast import DeviceCondition, DeviceReportStatus
from app.models.user import Role
from app.modules.devices.schemas import (
    DeviceCreate,
    DeviceReportCreate,
    DeviceReportUpdate,
)
from app.modules.media import s3
from app.modules.media.schemas import DeviceReportImageUploadRequest
from app.modules.rbac.permissions import (
    DEVICE_NETWORK_MANAGER_ROLES,
    DEVICE_STAFF_ROLES,
)


def test_device_create_defaults_to_working_and_rejects_extra_fields() -> None:
    device = DeviceCreate.model_validate(
        {
            "sensor_package_name": "Airbeam3:0018960E5F",
            "hub_id": 7,
        }
    )

    assert device.device_condition == DeviceCondition.WORKING

    with pytest.raises(ValidationError):
        DeviceCreate.model_validate(
            {
                "sensor_package_name": "Airbeam3:0018960E5F",
                "hub_id": 7,
                "unknown": True,
            }
        )


def test_device_create_requires_sensor_id_format() -> None:
    with pytest.raises(ValidationError):
        DeviceCreate.model_validate({"sensor_package_name": "AirBeam3-001"})
    with pytest.raises(ValidationError):
        DeviceCreate.model_validate({"sensor_package_name": "AirbeamMini: 0018960E5F"})
    assert DeviceCreate.model_validate(
        {"sensor_package_name": "AirbeamMini:0018960E5FB"}
    ).sensor_package_name == "AirbeamMini:0018960E5FB"


def test_fault_report_requires_details_and_supports_resolution() -> None:
    with pytest.raises(ValidationError):
        DeviceReportCreate.model_validate({"issue_details": "  "})

    update = DeviceReportUpdate.model_validate(
        {
            "status": "resolved",
            "resolution_notes": "Battery replaced and device tested.",
        }
    )
    assert update.status == DeviceReportStatus.RESOLVED


def test_device_roles_match_requested_scope() -> None:
    assert set(DEVICE_STAFF_ROLES) == {
        Role.HUB_COORDINATOR,
        Role.HUB_SUPERVISOR,
        Role.ADMIN,
    }
    assert set(DEVICE_NETWORK_MANAGER_ROLES) == {
        Role.HUB_SUPERVISOR,
        Role.ADMIN,
    }


def test_device_report_image_key_is_scoped_to_device(monkeypatch) -> None:
    monkeypatch.setattr(s3.settings, "FOLDER", "staging")
    upload = DeviceReportImageUploadRequest(
        file_name="Fault Evidence.JPG",
        content_type="image/jpeg",
        size_bytes=1024,
        sensor_package_name="AirBeam3 / Lagos 01",
    )

    key = s3.build_device_report_image_key(upload)

    assert key.startswith("staging/devices/airbeam3-lagos-01/reports/")
    assert re.search(r"/[0-9a-f]{32}-fault-evidence\.jpg$", key)
    assert s3.validate_device_report_image_key(key) == key

    with pytest.raises(ValueError, match="Invalid device report image key"):
        s3.validate_device_report_image_key("staging/private/report.jpg")
