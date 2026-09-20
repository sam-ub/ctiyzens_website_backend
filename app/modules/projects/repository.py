"""Database access for projects."""

import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.hub import Hub
from app.models.project import (
    Project,
    ProjectPartner,
    ProjectStage,
    ProjectStagePicture,
    ProjectStatus,
    project_hubs,
)
from app.models.run import Run
from app.models.user import User
from app.modules.projects.schemas import ActivationStatus, ProjectCreate
from app.modules.runs.slugs import slug_base

PROJECT_LOAD_OPTIONS = (
    selectinload(Project.hubs),
    selectinload(Project.stages).selectinload(ProjectStage.pictures),
    selectinload(Project.partners),
    selectinload(Project.activations),
)


async def get_hubs(db: AsyncSession, hub_ids: list[int]) -> list[Hub]:
    result = await db.execute(select(Hub).where(Hub.id.in_(hub_ids)).order_by(Hub.id))
    return list(result.scalars().all())


async def create_project(
    db: AsyncSession,
    data: ProjectCreate,
    creator: User,
    hubs: list[Hub],
) -> Project:
    project = Project(
        name=data.name,
        description=data.description,
        start_date=data.start_date,
        end_date=data.end_date,
        status=data.status,
        created_by_id=creator.id,
        hubs=hubs,
    )

    project.stages = [
        ProjectStage(
            name=stage.name,
            description=stage.description,
            position=stage_position,
            status=stage.status,
            start_date=stage.start_date,
            end_date=stage.end_date,
            pictures=[
                ProjectStagePicture(
                    url=picture.url,
                    alt_text=picture.alt_text,
                    caption=picture.caption,
                    position=picture_position,
                )
                for picture_position, picture in enumerate(stage.pictures, start=1)
            ],
        )
        for stage_position, stage in enumerate(data.stages, start=1)
    ]

    project.partners = [
        ProjectPartner(
            name=partner.name,
            role=partner.role,
            website_url=partner.website_url,
            logo_url=partner.logo_url,
        )
        for partner in data.partners
    ]

    hubs_by_id = {hub.id: hub for hub in hubs}
    default_hub = hubs[0] if len(hubs) == 1 else None
    project.activations = []
    for activation in data.activations:
        hub = hubs_by_id.get(activation.hub_id) if activation.hub_id else default_hub
        project.activations.append(
            Run(
                run_name=activation.name,
                public_slug=f"{slug_base(activation.name)}-{secrets.token_hex(4)}",
                run_description=activation.description,
                date=activation.date,
                starting_location=activation.location,
                city=hub.hub_city if hub else None,
                country=hub.country if hub else None,
                hub_ref_id=hub.id if hub else None,
                organiser_id=creator.id,
                organiser_email_address=creator.email,
                # Project activations always enter the normal run workflow
                # as drafts; project status does not publish their runs.
                cct_status=ActivationStatus.DRAFT.value,
            )
        )

    db.add(project)
    await db.flush()
    return project


async def get_project(db: AsyncSession, project_id: int) -> Project | None:
    result = await db.execute(
        select(Project).where(Project.id == project_id).options(*PROJECT_LOAD_OPTIONS)
    )
    return result.scalar_one_or_none()


async def list_projects(
    db: AsyncSession,
    *,
    status: ProjectStatus | None = None,
    hub_id: int | None = None,
) -> list[Project]:
    query = select(Project).options(*PROJECT_LOAD_OPTIONS)
    if status is not None:
        query = query.where(Project.status == status)
    if hub_id is not None:
        query = query.join(project_hubs).where(project_hubs.c.hub_id == hub_id)
    query = query.order_by(Project.start_date.desc(), Project.id.desc())
    result = await db.execute(query)
    return list(result.scalars().unique().all())
