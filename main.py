"""
App entrypoint: creates the FastAPI instance, mounts every module router,
registers exception handlers, and manages the DB engine's lifespan.

Run locally with: uvicorn main:app --reload
(or `python main.py`, or `docker compose up`)
"""

import asyncio
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.exceptions import AppError, app_error_handler
from app.core.logging import configure_logging
from app.db.base import Base
from app.db.session import engine

# Imported for their side effect of registering tables on Base.metadata —
# create_all() below only sees models that have actually been imported.
from app.models import (  # noqa: F401
    aircast,
    blog,
    feedback,
    hub,
    hub_page,
    insight_brief,
    project,
    run,
    training,
    training_reflection,
    user,
)
from app.modules.ai_assistant.router import router as ai_assistant_router
from app.modules.aircast_sessions.router import router as aircast_sessions_router
from app.modules.auth import router as auth_router
from app.modules.blog.router import router as blog_router
from app.modules.comms.router import router as comms_router
from app.modules.detty_december import router as detty_december
from app.modules.devices.router import router as devices_router
from app.modules.feedback.router import router as feedback_router
from app.modules.hubs.router import router as hubs_router
from app.modules.insight_briefs.router import router as insight_briefs_router
from app.modules.media.router import router as media_router
from app.modules.notifications.router import router as notifications_router
from app.modules.partners.router import router as partners_router
from app.modules.places.router import router as places_router
from app.modules.projects.router import router as projects_router
from app.modules.runs.router import router as runs_router
from app.modules.scoping import service as scoping_service
from app.modules.scoping.router import router as scoping_router
from app.modules.training.router import router as training_router
from app.modules.training_reflections.router import (
    router as training_reflections_router,
)
from app.modules.users.router import router as users_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()

    # Creates only tables that don't exist yet (checkfirst is the default):
    # existing tables are never altered or dropped, so column changes still
    # have to go through an Alembic migration.
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Load the Scoping view's open-sensor data for the main cities in the
    # background, so the first visitor does not wait for OpenAQ and AirQo.
    warm_task = None
    if settings.ENVIRONMENT != "test" and settings.SCOPING_WARM_CITIES.strip():
        warm_task = asyncio.create_task(
            scoping_service.warm(settings.SCOPING_WARM_CITIES.split(","))
        )

    # Detty December's grids and LGA figures, so the first visitor's report is quick.
    detty_task = None
    if settings.ENVIRONMENT != "test":
        detty_task = asyncio.create_task(detty_december.warm())

    yield
    if detty_task is not None and not detty_task.done():
        detty_task.cancel()
    if warm_task is not None and not warm_task.done():
        warm_task.cancel()
    await engine.dispose()


app = FastAPI(title="Cityzen Backend", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_exception_handler(AppError, app_error_handler)

app.include_router(auth_router)
app.include_router(users_router)
app.include_router(hubs_router)
app.include_router(insight_briefs_router)
app.include_router(runs_router)
app.include_router(aircast_sessions_router)
app.include_router(comms_router)
app.include_router(devices_router)
app.include_router(feedback_router)
app.include_router(media_router)
app.include_router(notifications_router)
app.include_router(partners_router)
app.include_router(places_router)
app.include_router(projects_router)
app.include_router(ai_assistant_router)
app.include_router(training_router)
app.include_router(training_reflections_router)
app.include_router(blog_router)
app.include_router(scoping_router)
app.include_router(detty_december.router)


@app.get("/health", tags=["health"])
async def health() -> dict[str, str]:
    return {"status": "Health all good chief"}


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
