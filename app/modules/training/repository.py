"""Database operations for training progress."""

import datetime

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.training import TrainingProgress


async def list_progress(
    db: AsyncSession,
    user_id: int,
) -> list[TrainingProgress]:
    result = await db.execute(
        select(TrainingProgress)
        .where(TrainingProgress.user_id == user_id)
        .order_by(TrainingProgress.item_id)
        .execution_options(populate_existing=True)
    )
    return list(result.scalars().all())


async def complete_lesson(
    db: AsyncSession,
    *,
    user_id: int,
    item_id: str,
) -> None:
    now = datetime.datetime.now(datetime.UTC)
    statement = insert(TrainingProgress).values(
        user_id=user_id,
        item_id=item_id,
        item_kind="lesson",
        completed_at=now,
    )
    statement = statement.on_conflict_do_update(
        constraint="uq_training_progress_user_item",
        set_={
            "item_kind": "lesson",
            "completed_at": func.coalesce(
                TrainingProgress.completed_at,
                statement.excluded.completed_at,
            ),
            "updated_at": func.now(),
        },
    )
    await db.execute(statement)


async def record_quiz_attempt(
    db: AsyncSession,
    *,
    user_id: int,
    item_id: str,
    score: int,
    total: int,
    passed: bool,
) -> None:
    now = datetime.datetime.now(datetime.UTC)
    statement = insert(TrainingProgress).values(
        user_id=user_id,
        item_id=item_id,
        item_kind="quiz",
        score=score,
        total=total,
        passed=passed,
        completed_at=now if passed else None,
    )
    already_passed = TrainingProgress.passed.is_(True)
    statement = statement.on_conflict_do_update(
        constraint="uq_training_progress_user_item",
        set_={
            "item_kind": "quiz",
            "score": case(
                (already_passed, TrainingProgress.score),
                else_=statement.excluded.score,
            ),
            "total": case(
                (already_passed, TrainingProgress.total),
                else_=statement.excluded.total,
            ),
            "passed": case(
                (already_passed, True),
                else_=statement.excluded.passed,
            ),
            "completed_at": func.coalesce(
                TrainingProgress.completed_at,
                statement.excluded.completed_at,
            ),
            "updated_at": func.now(),
        },
    )
    await db.execute(statement)


async def count_completed(db: AsyncSession, user_id: int) -> int:
    result = await db.execute(
        select(func.count(TrainingProgress.id)).where(
            TrainingProgress.user_id == user_id,
            TrainingProgress.completed_at.is_not(None),
        )
    )
    return int(result.scalar_one())
