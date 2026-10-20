"""Project business logic and response mapping."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.project import Project, ProjectStageStatus, ProjectStatus
from app.models.user import User
from app.modules.media.s3 import public_partner_media_url, public_project_media_url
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
        objectives=list(project.objectives or []),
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
                participant_count=stage.participant_count,
                pictures=[
                    StagePictureOut(
                        id=picture.id,
                        url=public_project_media_url(picture.url) or picture.url,
                        alt_text=picture.alt_text,
                        caption=picture.caption,
                        position=picture.position,
                    )
                    for picture in stage.pictures
                ],
                report_url=public_project_media_url(stage.report_url),
                report_filename=stage.report_filename,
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
                id=link.partner.id,
                name=link.partner.name,
                website_url=link.partner.website_url,
                logo_url=public_partner_media_url(link.partner.logo_url),
            )
            for link in project.partners
            if link.partner is not None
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

    found_partners = {
        partner.id: partner
        for partner in await repository.get_partners(db, data.partner_ids)
    }
    missing_partner_ids = [partner_id for partner_id in data.partner_ids if partner_id not in found_partners]
    if missing_partner_ids:
        missing = ", ".join(str(partner_id) for partner_id in missing_partner_ids)
        raise NotFoundError(f"Project partners not found: {missing}.")
    partners = [found_partners[partner_id] for partner_id in data.partner_ids]

    try:
        project = await repository.create_project(db, data, creator, hubs, partners)
        project_id = project.id
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    created = await repository.get_project(db, project_id)
    if created is None:
        raise NotFoundError("Project was created but could not be reloaded.")
    return _project_out(created)


async def update_project(
    db: AsyncSession,
    project_id: int,
    data: ProjectCreate,
) -> ProjectOut:
    project = await repository.get_project(db, project_id)
    if project is None:
        raise NotFoundError("Project not found.")

    hubs = await repository.get_hubs(db, data.hub_ids)
    found_hub_ids = {hub.id for hub in hubs}
    missing_hub_ids = sorted(set(data.hub_ids) - found_hub_ids)
    if missing_hub_ids:
        missing = ", ".join(str(hub_id) for hub_id in missing_hub_ids)
        raise NotFoundError(f"Project hubs not found: {missing}.")

    found_partners = {
        partner.id: partner
        for partner in await repository.get_partners(db, data.partner_ids)
    }
    missing_partner_ids = [
        partner_id for partner_id in data.partner_ids if partner_id not in found_partners
    ]
    if missing_partner_ids:
        missing = ", ".join(str(partner_id) for partner_id in missing_partner_ids)
        raise NotFoundError(f"Project partners not found: {missing}.")
    partners = [found_partners[partner_id] for partner_id in data.partner_ids]

    try:
        await repository.update_project(db, project, data, hubs, partners)
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    updated = await repository.get_project(db, project_id)
    if updated is None:
        raise NotFoundError("Project was updated but could not be reloaded.")
    return _project_out(updated)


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
