import pytest
from pydantic import ValidationError

from app.models.user import Role
from app.modules.users.schemas import AssignHubRequest, ChangeRoleRequest


def test_assign_hub_request_requires_a_hub() -> None:
    with pytest.raises(ValidationError):
        AssignHubRequest.model_validate({})

    assert AssignHubRequest.model_validate({"hub_id": 7}).hub_id == 7


def test_profile_update_accepts_editable_profile_fields() -> None:
    profile = AssignHubRequest.model_validate(
        {
            "first_name": "Ada",
            "last_name": "Okeke",
            "whatsapp_number": "+2348000000000",
            "sex": "woman",
            "user_location_country": "Nigeria",
            "short_bio": "Run leader",
            "profile_photo_url": "https://example.com/profile.jpg",
        }
    )

    assert profile.first_name == "Ada"
    assert str(profile.profile_photo_url) == "https://example.com/profile.jpg"


def test_change_role_request_uses_platform_roles() -> None:
    assert (
        ChangeRoleRequest.model_validate({"role": "run_leader"}).role
        == Role.RUN_LEADER
    )
