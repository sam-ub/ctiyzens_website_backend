"""Authenticated training progress endpoints."""

from fastapi import APIRouter, BackgroundTasks, Response

from app.core.deps import CurrentUser, DbSession
from app.modules.training import service
from app.modules.training.schemas import QuizAttemptCreate, TrainingProgressOut

router = APIRouter(prefix="/training", tags=["training"])


@router.get("/progress", response_model=TrainingProgressOut)
async def get_progress(
    db: DbSession,
    current_user: CurrentUser,
):
    return await service.get_progress(db, current_user)


@router.post(
    "/items/{item_id}/complete",
    response_model=TrainingProgressOut,
)
async def complete_lesson(
    item_id: str,
    db: DbSession,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    return await service.complete_lesson(db, current_user, item_id, background_tasks)


@router.post(
    "/items/{item_id}/quiz",
    response_model=TrainingProgressOut,
)
async def record_quiz_attempt(
    item_id: str,
    data: QuizAttemptCreate,
    db: DbSession,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
):
    return await service.record_quiz_attempt(
        db,
        current_user,
        item_id,
        data,
        background_tasks,
    )


@router.get(
    "/tracks/{track_id}/certificate",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
async def download_certificate(
    track_id: str,
    db: DbSession,
    current_user: CurrentUser,
):
    """The same certificate the completion email carries, re-downloadable."""
    pdf, filename = await service.build_certificate(db, current_user, track_id)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
