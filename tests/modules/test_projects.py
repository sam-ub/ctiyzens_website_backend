import pytest
from pydantic import ValidationError

from app.models.hub import Hub
from app.models.run import Run
from app.models.user import Role, User
from app.modules.projects import repository
from app.modules.projects.router import PROJECT_CREATOR_ROLES
from app.modules.projects.schemas import ProjectCreate


def project_payload() -> dict:
    return {
        "name": "Clean Air Neighbourhoods",
        "description": "Community-led air quality activations across Lagos.",
        "start_date": "2026-09-01",
        "end_date": "2026-12-15",
        "status": "upcoming",
        "hub_ids": [7],
        "stages": [
            {
                "name": "Community mobilisation",
                "status": "upcoming",
                "pictures": [
                    {
                        "url": "https://cdn.example.test/mobilisation.jpg",
                        "alt_text": "Community planning session",
                    }
                ],
            }
        ],
        "activations": [
            {"name": "Ogudu activation"},
            {"name": "Ikeja activation"},
        ],
        "partners": [{"name": "Lagos City Partner", "role": "Delivery partner"}],
    }


def test_project_contract_accepts_multiple_activations() -> None:
    project = ProjectCreate.model_validate(project_payload())

    assert project.name == "Clean Air Neighbourhoods"
    assert [activation.name for activation in project.activations] == [
        "Ogudu activation",
        "Ikeja activation",
    ]
    assert len(project.stages[0].pictures) == 1


def test_project_contract_rejects_activation_status_override() -> None:
    payload = project_payload()
    payload["activations"][0]["status"] = "published"

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ProjectCreate.model_validate(payload)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            {"hub_ids": [7, 8]},
            "each activation must specify hub_id",
        ),
        (
            {
                "activations": [
                    {
                        "name": "Ogudu activation",
                        "hub_id": 99,
                    }
                ]
            },
            "is not one of the project's hubs",
        ),
        (
            {
                "activations": [
                    {
                        "name": "Ogudu activation",
                        "date": "2027-01-01",
                    }
                ]
            },
            "date must fall within the project period",
        ),
    ],
)
def test_project_contract_rejects_ambiguous_or_invalid_activations(
    change: dict,
    message: str,
) -> None:
    payload = project_payload()
    payload.update(change)

    with pytest.raises(ValidationError, match=message):
        ProjectCreate.model_validate(payload)


def test_only_approved_roles_can_create_projects() -> None:
    assert set(PROJECT_CREATOR_ROLES) == {
        Role.HUB_COORDINATOR,
        Role.RUN_LEADER,
        Role.HUB_SUPERVISOR,
        Role.ADMIN,
        Role.COMMS,
    }
    assert Role.RUN_TRACKER not in PROJECT_CREATOR_ROLES
    assert Role.RUNNER not in PROJECT_CREATOR_ROLES


class FakeSession:
    def __init__(self) -> None:
        self.added = None
        self.flushed = False

    def add(self, value) -> None:
        self.added = value

    async def flush(self) -> None:
        self.flushed = True


@pytest.mark.asyncio
async def test_project_creation_builds_lightweight_runs_for_activations() -> None:
    data = ProjectCreate.model_validate(project_payload())
    creator = User(
        id=42,
        first_name="Project",
        last_name="Coordinator",
        email="coordinator@example.test",
        sex="unknown",
        work_sector="community",
        role=Role.HUB_COORDINATOR,
    )
    hub = Hub(
        id=7,
        hub_name="Lagos Hub",
        hub_city="Lagos",
        country="Nigeria",
    )
    db = FakeSession()

    project = await repository.create_project(db, data, creator, [hub])  # type: ignore[arg-type]

    assert db.added is project
    assert db.flushed is True
    assert len(project.activations) == 2
    assert all(isinstance(activation, Run) for activation in project.activations)
    assert [activation.run_name for activation in project.activations] == [
        "Ogudu activation",
        "Ikeja activation",
    ]
    assert all(activation.hub_ref_id == 7 for activation in project.activations)
    assert all(activation.organiser_id == 42 for activation in project.activations)
    assert [activation.cct_status for activation in project.activations] == [
        "draft",
        "draft",
    ]
    assert len(project.stages[0].pictures) == 1
    assert project.partners[0].name == "Lagos City Partner"
