"""Save and summarise answers to the Shared Reflections wheel."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.training_reflection import TrainingReflection
from app.modules.training_reflections.schemas import (
    STATEMENT_KEYS,
    ReflectionMine,
    ReflectionOut,
    ReflectionSave,
    ReflectionSummary,
)


def _has_answer(row: TrainingReflection) -> bool:
    return bool(row.scores or row.stood_out or row.healthier)


def summarise(rows: list[TrainingReflection], client_id: str | None) -> ReflectionSummary:
    answered = [row for row in rows if _has_answer(row)]
    mine = next((row for row in answered if client_id and row.client_id == client_id), None)

    averages: dict[str, float] = {}
    for key in STATEMENT_KEYS:
        values = [row.scores[key] for row in answered if key in row.scores]
        if values:
            averages[key] = round(sum(values) / len(values), 2)

    return ReflectionSummary(
        count=len(answered),
        averages=averages,
        others=[row.scores for row in answered if row is not mine and row.scores],
        mine=(
            ReflectionMine(scores=mine.scores, stood_out=mine.stood_out, healthier=mine.healthier)
            if mine
            else None
        ),
    )


async def _all(db: AsyncSession) -> list[TrainingReflection]:
    result = await db.execute(select(TrainingReflection).order_by(TrainingReflection.id))
    return list(result.scalars().all())


async def get_summary(db: AsyncSession, client_id: str | None) -> ReflectionSummary:
    return summarise(await _all(db), client_id)


async def save(db: AsyncSession, data: ReflectionSave) -> ReflectionSummary:
    """Create or replace this browser's answer, then return the new summary."""

    result = await db.execute(
        select(TrainingReflection).where(TrainingReflection.client_id == data.client_id)
    )
    row = result.scalar_one_or_none()
    if row is None:
        row = TrainingReflection(client_id=data.client_id)
        db.add(row)
    row.scores = data.scores
    row.stood_out = data.stood_out
    row.healthier = data.healthier
    await db.commit()
    return await get_summary(db, data.client_id)


async def list_reflections(db: AsyncSession) -> list[ReflectionOut]:
    rows = [row for row in await _all(db) if _has_answer(row)]
    rows.sort(key=lambda row: row.updated_at, reverse=True)
    return [
        ReflectionOut(
            id=row.id,
            scores=row.scores,
            stood_out=row.stood_out,
            healthier=row.healthier,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
        for row in rows
    ]
