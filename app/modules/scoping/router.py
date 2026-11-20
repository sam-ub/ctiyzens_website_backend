"""
Scoping: open, fixed sensors (OpenAQ, AirQo) around a hub city. Public, like
the rest of the data portal.

- GET /scoping/cities                      cities the view covers
- GET /scoping/cities/{key}                sensors with a year of daily PM2.5, plus run routes
- GET /scoping/sensors/{sensor_id}/hours   average PM2.5 by hour of day (OpenAQ sensors)
- GET /scoping/runs/{run_id}/static        fixed sensors within 5 km of a run, hourly around it
"""

from fastapi import APIRouter

from app.core.deps import DbSession
from app.modules.scoping import run_static, service
from app.modules.scoping.schemas import HourOfDayOut, RunStaticOut, ScopingCityOut, ScopingCityRef

router = APIRouter(prefix="/scoping", tags=["scoping"])


@router.get("/cities", response_model=list[ScopingCityRef])
async def list_cities():
    return service.list_cities()


@router.get("/cities/{key}", response_model=ScopingCityOut)
async def get_city(key: str, db: DbSession):
    return await service.get_city(db, key)


@router.get("/sensors/{sensor_id}/hours", response_model=HourOfDayOut)
async def hour_of_day(sensor_id: str):
    return await service.hour_of_day(sensor_id)


@router.get("/runs/{run_id}/static", response_model=RunStaticOut)
async def run_static_sensors(run_id: int, db: DbSession):
    return await run_static.get_run_static(db, run_id)
