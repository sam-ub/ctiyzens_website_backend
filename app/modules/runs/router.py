"""
Runs module router.

Public endpoints (no auth):
- GET /runs
- GET /runs/{run_id}/readings
"""
from fastapi import APIRouter, Query

from app.core.deps import DbSession
from app.modules.runs import service
from app.modules.runs.schemas import RunOut, RunReadingsOut

router = APIRouter(prefix="/runs", tags=["runs"])


@router.get("", response_model=list[RunOut])
async def list_runs(db: DbSession):
    return await service.list_runs(db)


@router.get("/{run_id}/readings", response_model=RunReadingsOut)
async def get_run_readings(
    run_id: int,
    db: DbSession,
    limit: int = Query(default=2000, ge=1, le=10000),
    offset: int = Query(default=0, ge=0),
):
    return await service.get_run_readings(db, run_id, limit=limit, offset=offset)
