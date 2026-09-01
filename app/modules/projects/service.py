"""Project business logic and response mapping."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.project import Project, ProjectStageStatus, ProjectStatus
from app.models.user import User
from app.modules.projects import repository
from app.modules.projects.schemas import (
    ActivationStatus,
    HubReferenceOut,
    ProjectActivationOut,
    ProjectCreate,
    ProjectOut,
    ProjectPartnerOut,
    ProjectStageOut,
    StagePictureOut,
)


def _project_out(project: Project) -> ProjectOut:
    return ProjectOut(
        id=project.id,
        name=project.name,
        description=project.description,
        start_date=project.start_date,
        end_date=project.end_date,
        status=ProjectStatus(project.status),
        created_by_id=project.created_by_id,
        created_at=project.created_at,
        updated_at=project.updated_at,
        hubs=[
            HubReferenceOut(
                id=hub.id,
                name=hub.hub_name,
                city=hub.hub_city,
                country=hub.country,
            )
            for hub in project.hubs
        ],
        stages=[
            ProjectStageOut(
                id=stage.id,
                name=stage.name,
                description=stage.description,
                position=stage.position,
                status=ProjectStageStatus(stage.status),
                start_date=stage.start_date,
                end_date=stage.end_date,
                pictures=[
                    StagePictureOut(
                        id=picture.id,
                        url=picture.url,
                        alt_text=picture.alt_text,
                        caption=picture.caption,
                        position=picture.position,
                    )
                    for picture in stage.pictures
                ],
            )
            for stage in project.stages
        ],
        activations=[
            ProjectActivationOut(
                id=activation.id,
                name=activation.run_name or "",
                description=activation.run_description,
                status=ActivationStatus(activation.cct_status),
                hub_id=activation.hub_ref_id,
                date=activation.date,
                location=activation.starting_location,
            )
            for activation in project.activations
        ],
        partners=[
            ProjectPartnerOut(
                id=partner.id,
                name=partner.name,
                role=partner.role,
                website_url=partner.website_url,
                logo_url=partner.logo_url,
            )
            for partner in project.partners
        ],
    )


async def create_project(
    db: AsyncSession,
    data: ProjectCreate,
    creator: User,
) -> ProjectOut:
    hubs = await repository.get_hubs(db, data.hub_ids)
    found_hub_ids = {hub.id for hub in hubs}
    missing_hub_ids = sorted(set(data.hub_ids) - found_hub_ids)
    if missing_hub_ids:
        missing = ", ".join(str(hub_id) for hub_id in missing_hub_ids)
        raise NotFoundError(f"Project hubs not found: {missing}.")

    try:
        project = await repository.create_project(db, data, creator, hubs)
        project_id = project.id
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    created = await repository.get_project(db, project_id)
    if created is None:
        raise NotFoundError("Project was created but could not be reloaded.")
    return _project_out(created)


async def get_project(db: AsyncSession, project_id: int) -> ProjectOut:
    project = await repository.get_project(db, project_id)
    if project is None:
        raise NotFoundError("Project not found.")
    return _project_out(project)


async def list_projects(
    db: AsyncSession,
    *,
    status: ProjectStatus | None = None,
    hub_id: int | None = None,
) -> list[ProjectOut]:
    projects = await repository.list_projects(db, status=status, hub_id=hub_id)
    return [_project_out(project) for project in projects]
