"""Database access for projects."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.hub import Hub
from app.models.project import (
    Partner,
    Project,
    ProjectPartner,
    ProjectStage,
    ProjectStagePicture,
    ProjectStatus,
    project_hubs,
)
from app.models.user import User
from app.modules.projects.schemas import ProjectCreate

PROJECT_LOAD_OPTIONS = (
    selectinload(Project.hubs),
    selectinload(Project.stages).selectinload(ProjectStage.pictures),
    selectinload(Project.partners).selectinload(ProjectPartner.partner),
    selectinload(Project.activations),
)


async def get_hubs(db: AsyncSession, hub_ids: list[int]) -> list[Hub]:
    result = await db.execute(select(Hub).where(Hub.id.in_(hub_ids)).order_by(Hub.id))
    return list(result.scalars().all())


async def get_partners(db: AsyncSession, partner_ids: list[int]) -> list[Partner]:
    if not partner_ids:
        return []
    result = await db.execute(select(Partner).where(Partner.id.in_(partner_ids)))
    return list(result.scalars().all())


async def create_project(
    db: AsyncSession,
    data: ProjectCreate,
    creator: User,
    hubs: list[Hub],
    partners: list[Partner],
) -> Project:
    project = Project(
        name=data.name,
        description=data.description,
        objectives=data.objectives or None,
        start_date=data.start_date,
        end_date=data.end_date,
        status=data.status,
        created_by_id=creator.id,
        hubs=hubs,
    )

    project.stages = _stage_rows(data)

    project.partners = [ProjectPartner(partner=partner) for partner in partners]

    db.add(project)
    await db.flush()
    return project


def _stage_rows(data: ProjectCreate) -> list[ProjectStage]:
    return [
        ProjectStage(
            name=stage.name,
            description=stage.description,
            position=stage_position,
            status=stage.status,
            start_date=stage.start_date,
            end_date=stage.end_date,
            participant_count=stage.participant_count,
            report_url=stage.report_url,
            report_filename=stage.report_filename,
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


async def update_project(
    db: AsyncSession,
    project: Project,
    data: ProjectCreate,
    hubs: list[Hub],
    partners: list[Partner],
) -> Project:
    """Replace the editable project fields. Linked runs stay attached."""

    project.name = data.name
    project.description = data.description
    project.objectives = data.objectives or None
    project.start_date = data.start_date
    project.end_date = data.end_date
    project.status = data.status
    project.hubs = hubs
    project.stages.clear()
    project.partners.clear()
    await db.flush()
    project.stages = _stage_rows(data)
    project.partners = [ProjectPartner(partner=partner) for partner in partners]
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
