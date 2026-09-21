"""Feedback submission, listing, and admin notification."""

from fastapi import BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feedback import Feedback
from app.models.user import Role, User
from app.modules.feedback import repository
from app.modules.feedback.schemas import FeedbackCreate, FeedbackOut
from app.modules.notifications import service as notification_service


def _out(feedback: Feedback, user: User) -> FeedbackOut:
    return FeedbackOut(
        id=feedback.id,
        user_id=user.id,
        user_name=f"{user.first_name} {user.last_name}".strip(),
        user_email=user.email,
        title=feedback.title,
        description=feedback.description,
        picture_url=feedback.picture_url,
        created_at=feedback.created_at,
    )


async def create_feedback(
    db: AsyncSession,
    data: FeedbackCreate,
    user: User,
    background_tasks: BackgroundTasks,
) -> FeedbackOut:
    feedback = Feedback(
        user_id=user.id,
        title=data.title,
        description=data.description,
        picture_url=str(data.picture_url) if data.picture_url else None,
    )
    db.add(feedback)
    await db.commit()
    await db.refresh(feedback)

    admins = await notification_service.users_with_roles(db, {Role.ADMIN})
    await notification_service.deliver(
        db,
        admins,
        notification_type="feedback_submitted",
        title=f"New feedback: {feedback.title}",
        body=f"{user.first_name} {user.last_name} submitted new feedback.",
        href="/dashboard/feedback",
        background_tasks=background_tasks,
        queue_email=False,
    )
    return _out(feedback, user)


async def list_feedback(
    db: AsyncSession,
    *,
    limit: int,
    offset: int,
) -> list[FeedbackOut]:
    rows = await repository.list_feedback(db, limit=limit, offset=offset)
    return [_out(feedback, user) for feedback, user in rows]
