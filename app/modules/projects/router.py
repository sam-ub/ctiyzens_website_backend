"""Project endpoints.

Reads are public because projects are rendered on the public website.
Creation requires one of the approved operational roles. The product term
"hub leader" maps to the existing RUN_LEADER role in this backend.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.deps import DbSession, require_role
from app.models.project import ProjectStatus
from app.models.user import User
from app.modules.projects import service
from app.modules.projects.schemas import ProjectCreate, ProjectOut
from app.modules.rbac.permissions import PROJECT_CREATOR_ROLES

router = APIRouter(prefix="/projects", tags=["projects"])

ProjectCreator = Annotated[User, Depends(require_role(*PROJECT_CREATOR_ROLES))]


@router.get("", response_model=list[ProjectOut])
async def list_projects(
    db: DbSession,
    project_status: Annotated[ProjectStatus | None, Query(alias="status")] = None,
    hub_id: Annotated[int | None, Query(ge=1)] = None,
):
    return await service.list_projects(
        db,
        status=project_status,
        hub_id=hub_id,
    )


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(project_id: int, db: DbSession):
    return await service.get_project(db, project_id)


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(data: ProjectCreate, db: DbSession, creator: ProjectCreator):
    return await service.create_project(db, data, creator)


@router.put("/{project_id}", response_model=ProjectOut)
async def update_project(
    project_id: int,
    data: ProjectCreate,
    db: DbSession,
    _editor: ProjectCreator,
):
    return await service.update_project(db, project_id, data)
