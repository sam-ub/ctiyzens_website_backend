"""
Pull AirBeam readings for a past run from the private AirCast sync service.

Dispatched via FastAPI BackgroundTasks after an admin confirms the sensors.
The request returns as soon as the job is queued. Failures are logged here
and do not change the run.
"""
from __future__ import annotations

import datetime
import logging

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


def aircast_sync_payload(
    run_date: datetime.date,
    run_id: int,
    sensor_package_names: list[str],
) -> dict:
    """Body expected by the private AirCast sync service."""

    return {
        "date": run_date.isoformat(),
        "devices": [[name, run_id] for name in sensor_package_names],
    }


async def sync_aircast_devices(
    run_id: int,
    run_date: str,
    sensor_package_names: list[str],
) -> None:
    if not settings.AIRCAST_SYNC_TOKEN.strip() or not settings.AIRCAST_SYNC_URL.strip():
        logger.error("AirCast sync skipped — URL or token is not configured")
        return

    payload = aircast_sync_payload(
        datetime.date.fromisoformat(run_date),
        run_id,
        sensor_package_names,
    )
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(
                settings.AIRCAST_SYNC_URL,
                json=payload,
                headers={"X-Sync-Token": settings.AIRCAST_SYNC_TOKEN},
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        logger.exception(
            "AirCast sync failed for run %s: %s %s",
            run_id,
            exc.response.status_code,
            exc.response.text[:300],
        )
        return
    except httpx.HTTPError:
        logger.exception("AirCast sync could not be reached for run %s", run_id)
        return

    logger.info(
        "AirCast sync finished for run %s on %s (%s sensors)",
        run_id,
        run_date,
        len(sensor_package_names),
    )
