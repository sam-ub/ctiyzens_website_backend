import datetime

import pytest
from pydantic import ValidationError

from app.modules.runs.schemas import AircastSyncRequest
from app.tasks.aircast import aircast_sync_payload


def test_aircast_sync_payload_uses_run_date_and_repeats_run_id():
    payload = aircast_sync_payload(
        datetime.date(2026, 9, 12),
        165,
        ["AirBeam3:94E68660FDF4", "AirBeam3:9423450FDF4"],
    )
    assert payload == {
        "date": "2026-09-12",
        "devices": [
            ["AirBeam3:94E68660FDF4", 165],
            ["AirBeam3:9423450FDF4", 165],
        ],
    }


def test_aircast_sync_request_rejects_duplicate_sensors():
    with pytest.raises(ValidationError):
        AircastSyncRequest(
            sensor_package_names=["AirBeam3:94E68660FDF4", "AirBeam3:94E68660FDF4"]
        )
