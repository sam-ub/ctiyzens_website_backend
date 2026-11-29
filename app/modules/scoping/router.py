"""
Scoping: open, fixed sensors (OpenAQ, AirQo) around a hub city. Public, like
the rest of the data portal.

- GET /scoping/cities                      cities the view covers
- GET /scoping/cities/{key}                sensors with a year of daily PM2.5, plus run routes
- GET /scoping/cities/{key}/observations   Cityzens app observations, last 24 months
- GET /scoping/observations/{id}           one observation in full, for the side panel
- GET /scoping/sensors/{sensor_id}/hours   average PM2.5 by hour of day (OpenAQ sensors)
- GET /scoping/runs/{run_id}/static        fixed sensors within 5 km of a run, hourly around it
"""

from fastapi import APIRouter

from app.core.deps import DbSession
from app.modules.scoping import observations, run_static, service
from app.modules.scoping.schemas import (
    HourOfDayOut,
    RunStaticOut,
    ScopingCityOut,
    ScopingCityRef,
    ScopingObservationDetailOut,
    ScopingObservationsOut,
)

router = APIRouter(prefix="/scoping", tags=["scoping"])


@router.get("/cities", response_model=list[ScopingCityRef])
async def list_cities():
    return service.list_cities()


@router.get("/cities/{key}", response_model=ScopingCityOut)
async def get_city(key: str, db: DbSession):
    return await service.get_city(db, key)


@router.get("/cities/{key}/observations", response_model=ScopingObservationsOut)
async def city_observations(key: str, db: DbSession):
    return await observations.observations_in(db, service.city_or_404(key))


@router.get("/observations/{observation_id}", response_model=ScopingObservationDetailOut)
async def observation_detail(observation_id: int, db: DbSession):
    return await observations.get_observation(db, observation_id)


@router.get("/sensors/{sensor_id}/hours", response_model=HourOfDayOut)
async def hour_of_day(sensor_id: str):
    return await service.hour_of_day(sensor_id)


@router.get("/runs/{run_id}/static", response_model=RunStaticOut)
async def run_static_sensors(run_id: int, db: DbSession):
    return await run_static.get_run_static(db, run_id)
