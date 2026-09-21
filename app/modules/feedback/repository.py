"""Database operations for feedback."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feedback import Feedback
from app.models.user import User


async def list_feedback(
    db: AsyncSession,
    *,
    limit: int,
    offset: int,
) -> list[tuple[Feedback, User]]:
    rows = await db.execute(
        select(Feedback, User)
        .join(User, User.id == Feedback.user_id)
        .order_by(Feedback.created_at.desc(), Feedback.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(rows.tuples().all())
