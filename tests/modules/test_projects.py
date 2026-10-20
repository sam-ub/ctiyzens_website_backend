import pytest
from pydantic import ValidationError

from app.models.hub import Hub
from app.models.project import Partner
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
                "report_url": "https://cdn.example.test/mobilisation.pdf",
                "report_filename": "mobilisation.pdf",
            }
        ],
        "partner_ids": [3],
    }


def test_project_contract_accepts_a_project_without_runs() -> None:
    project = ProjectCreate.model_validate(project_payload())

    assert project.name == "Clean Air Neighbourhoods"
    assert "activations" not in ProjectCreate.model_fields
    assert project.partner_ids == [3]
    assert "partners" not in ProjectCreate.model_fields
    assert len(project.stages[0].pictures) == 1
    assert project.stages[0].report_filename == "mobilisation.pdf"
    assert project.stages[0].participant_count is None
    assert project.objectives == []


def test_project_contract_keeps_objectives_in_order_and_drops_blanks() -> None:
    payload = project_payload()
    payload["objectives"] = ["  Cut roadside PM2.5  ", "   ", "Train 40 youth sensors"]

    project = ProjectCreate.model_validate(payload)

    assert project.objectives == ["Cut roadside PM2.5", "Train 40 youth sensors"]


def test_project_contract_rejects_duplicate_hubs() -> None:
    payload = project_payload()
    payload["hub_ids"] = [7, 7]

    with pytest.raises(ValidationError, match="hub_ids must not contain duplicates"):
        ProjectCreate.model_validate(payload)


def test_project_contract_rejects_duplicate_partners() -> None:
    payload = project_payload()
    payload["partner_ids"] = [3, 3]

    with pytest.raises(ValidationError, match="partner_ids must not contain duplicates"):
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
async def test_project_creation_does_not_create_runs() -> None:
    payload = project_payload()
    payload["stages"][0]["participant_count"] = 40
    data = ProjectCreate.model_validate(payload)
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

    partner = Partner(id=3, name="Lagos City Partner", logo_url="https://cdn.example.test/logo.png")
    project = await repository.create_project(db, data, creator, [hub], [partner])  # type: ignore[arg-type]

    assert db.added is project
    assert db.flushed is True
    assert project.activations == []
    assert project.stages[0].report_url == "https://cdn.example.test/mobilisation.pdf"
    assert project.stages[0].participant_count == 40
    assert len(project.stages[0].pictures) == 1
    assert project.partners[0].partner is partner
    assert project.objectives is None
