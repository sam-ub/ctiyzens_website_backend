import pytest
from pydantic import ValidationError

from app.modules.users.schemas import AssignHubRequest


def test_assign_hub_request_requires_a_hub() -> None:
    with pytest.raises(ValidationError):
        AssignHubRequest.model_validate({})

    assert AssignHubRequest.model_validate({"hub_id": 7}).hub_id == 7
