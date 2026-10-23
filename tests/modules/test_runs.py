import datetime
import json

import pytest
from pydantic import ValidationError

from app.modules.runs.schemas import (
    RUN_CONSENT_VERSION,
    BookingOut,
    InvitationAcceptRequest,
    JoinRunRequest,
    RunCreate,
    RunOut,
)
from app.modules.runs.service import route_distance_km
from app.modules.runs.slugs import slug_base


def run_payload(**changes):
    payload = {
        "run_name": "Clean air run",
        "description": "A community monitoring run.",
        "date": datetime.datetime.now(datetime.UTC).date(),
        "start_time": "09:30:00",
        "starting_address": "1 Main Road",
        "meeting_address": "Community centre",
        "country": "South Africa",
        "hub_ref_id": 3,
        "whatsapp_link": "https://chat.whatsapp.com/example",
        "sensor_package_names": ["Airbeam3:001"],
        "route": {
            "type": "LineString",
            "coordinates": [[18.4241, -33.9249], [18.4341, -33.9149]],
        },
    }
    payload.update(changes)
    return payload


def test_run_create_accepts_linestring_and_computes_distance() -> None:
    run = RunCreate.model_validate(run_payload())

    distance = route_distance_km(run.route)

    assert 1.4 < distance < 1.5


def test_run_create_accepts_feature_route() -> None:
    route = {
        "type": "Feature",
        "properties": {"name": "route"},
        "geometry": {
            "type": "LineString",
            "coordinates": [[36.8219, -1.2921], [36.8319, -1.2821]],
        },
    }

    assert RunCreate.model_validate(run_payload(route=route)).route == route


@pytest.mark.parametrize(
    "changes",
    [
        {"sensor_package_names": []},
        {"sensor_package_names": ["Airbeam3:001", "Airbeam3:001"]},
        {"whatsapp_link": None},
    ],
)
def test_run_create_requires_sensors_and_whatsapp(changes) -> None:
    with pytest.raises(ValidationError):
        RunCreate.model_validate(run_payload(**changes))


def test_run_slug_is_readable_and_ascii() -> None:
    assert slug_base("Lagos Clean Air Run!") == "lagos-clean-air-run"


def test_run_out_deserializes_route_and_exposes_approval_details() -> None:
    route = {
        "type": "LineString",
        "coordinates": [[18.4241, -33.9249], [18.4341, -33.9149]],
    }

    run = RunOut.model_validate(
        {
            "id": 12,
            "public_slug": "clean-air-run",
            "run_name": "Clean air run",
            "run_description": "A community monitoring run.",
            "run_distance": 1.45,
            "route": json.dumps(route),
            "date": None,
            "starting_time": None,
            "city": "Cape Town",
            "country": "South Africa",
            "starting_address": "1 Main Road",
            "starting_location": "Community centre",
            "end_address": "-33.9149, 18.4341",
            "run_image": "https://example.com/run.jpg",
            "project_id": None,
            "whatsapp_group_chat_link": None,
            "hub_ref_id": 3,
            "hub_name": "Cape Town Hub",
            "organiser_id": 7,
            "organiser_email_address": "leader@example.com",
            "cct_status": "pending",
        }
    )

    assert run.route == route
    assert run.hub_name == "Cape Town Hub"
    assert run.organiser_email_address == "leader@example.com"


@pytest.mark.parametrize(
    "route",
    [
        {"type": "LineString", "coordinates": [[18.4, -33.9]]},
        {"type": "Point", "coordinates": [18.4, -33.9]},
        {"type": "LineString", "coordinates": [[181, -33.9], [18.5, -33.8]]},
    ],
)
def test_run_create_rejects_invalid_routes(route) -> None:
    with pytest.raises(ValidationError):
        RunCreate.model_validate(run_payload(route=route))


def test_booking_out_exposes_participant_contact_fields() -> None:
    booking = BookingOut.model_validate(
        {
            "id": 4,
            "run_id": 12,
            "runner_id": 9,
            "runner_first_name": "Ada",
            "runner_last_name": "Okeke",
            "runner_shirt_size": "M",
            "email_address": "ada@example.com",
            "whatsapp_number": "+2348000000000",
        }
    )

    assert booking.runner_first_name == "Ada"
    assert booking.email_address == "ada@example.com"
    assert booking.runner_shirt_size == "M"
    assert booking.whatsapp_number == "+2348000000000"


def consent() -> dict:
    return {"consent_accepted": True, "consent_version": RUN_CONSENT_VERSION}


def test_join_request_allows_runs_without_shirt_sizes() -> None:
    request = JoinRunRequest.model_validate(
        {"whatsapp_number": "+66800000000", **consent()}
    )

    assert request.shirt_size is None


@pytest.mark.parametrize(
    "changes",
    [
        {"consent_accepted": None, "consent_version": None},
        {"consent_accepted": False},
        {"consent_version": "2000-01-01"},
    ],
)
def test_join_request_requires_current_consent(changes) -> None:
    payload = {"whatsapp_number": "+66800000000", **consent(), **changes}
    payload = {key: value for key, value in payload.items() if value is not None}

    with pytest.raises(ValidationError):
        JoinRunRequest.model_validate(payload)


def test_invitation_accept_requires_consent() -> None:
    with pytest.raises(ValidationError):
        InvitationAcceptRequest.model_validate({"whatsapp_number": "+66800000000"})

    accepted = InvitationAcceptRequest.model_validate(
        {"whatsapp_number": "+66800000000", **consent()}
    )
    assert accepted.consent_version == RUN_CONSENT_VERSION


def test_only_admin_and_hub_supervisor_can_delete_runs() -> None:
    from app.models.user import Role
    from app.modules.runs.service import _can_delete_run

    class Actor:
        def __init__(self, role: Role) -> None:
            self.role = role

    assert _can_delete_run(Actor(Role.ADMIN))
    assert _can_delete_run(Actor(Role.HUB_SUPERVISOR))
    assert not _can_delete_run(Actor(Role.HUB_COORDINATOR))
    assert not _can_delete_run(Actor(Role.RUN_LEADER))
    assert not _can_delete_run(Actor(Role.RUNNER))
