"""
Publish a Cityzens run into Spotteron so it appears in the mobile app.

Dispatched via FastAPI BackgroundTasks after first publish (staff create, or
approve). Failures are logged and do not roll back the run.
"""
from __future__ import annotations

import datetime
import json
import logging
from typing import Any

import httpx

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models.run import Run

logger = logging.getLogger(__name__)

SPOTTERON_TOKEN_URL = "https://www.spotteron.com/oauth2/access_token"
SPOTTERON_IMPORT_URL = "https://www.spotteron.com/api/v2.4/activities/import"
SPOTTERON_TYPE_ID = "10"
SPOTTERON_TOPIC_ID = "67"
SPOTTERON_TIMEZONE = "UTC"


def route_linestring(route: Any) -> dict[str, Any] | None:
    """Return a GeoJSON LineString from stored route JSON."""
    value = route
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    if not isinstance(value, dict):
        return None
    geometry = value["geometry"] if value.get("type") == "Feature" else value
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
        return None
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        return None
    return {"type": "LineString", "coordinates": coordinates}


def activity_start(date: datetime.date | None, start_time: datetime.time | None) -> str | None:
    if date is None:
        return None
    clock = start_time or datetime.time(0, 0)
    return f"{date.isoformat()} {clock.strftime('%H:%M:%S')}"


def activity_end(date: datetime.date | None) -> str | None:
    if date is None:
        return None
    return f"{date.isoformat()} 23:59:00"


def spotteron_form_fields(
    *,
    run_id: int,
    title: str,
    description: str,
    city: str,
    start: str,
    end: str,
    geometry: dict[str, Any],
) -> dict[str, str]:
    return {
        "data[attributes][type_id]": SPOTTERON_TYPE_ID,
        "data[attributes][topic_id]": SPOTTERON_TOPIC_ID,
        "data[attributes][category]": "default",
        "data[attributes][title][en-GB]": title,
        "data[attributes][description][en-GB]": description,
        "data[attributes][geometry_type]": "GeoJSON",
        "data[attributes][location][en-GB]": city,
        "data[attributes][geometry]": json.dumps(geometry, separators=(",", ":")),
        "data[attributes][start]": start,
        "data[attributes][end]": end,
        "data[attributes][timezone]": SPOTTERON_TIMEZONE,
        "data[attributes][source_id]": str(run_id),
    }


def parse_spotteron_activity_id(payload: Any) -> int | None:
    if not isinstance(payload, dict):
        return None
    raw = payload.get("id")
    data = payload.get("data")
    if isinstance(data, dict):
        raw = raw if raw is not None else data.get("id")
        attributes = data.get("attributes")
        if isinstance(attributes, dict) and raw is None:
            raw = attributes.get("id")
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str) and raw.isdigit():
        return int(raw)
    return None


async def generate_token(client: httpx.AsyncClient) -> str:
    """Mint a short-lived Spotteron Bearer token from the client secret."""
    response = await client.post(
        SPOTTERON_TOKEN_URL,
        data={
            "grant_type": "client_credentials",
            "client_id": settings.SPOTTERON_CLIENT_ID,
            "client_secret": settings.SPOTTERON_TOKEN,
        },
    )
    response.raise_for_status()
    access_token = response.json().get("access_token")
    if not access_token:
        raise RuntimeError("Spotteron token response did not include access_token.")
    return access_token


async def import_activity(client: httpx.AsyncClient, fields: dict[str, str]) -> Any:
    access_token = await generate_token(client)
    response = await client.post(
        SPOTTERON_IMPORT_URL,
        headers={"Authorization": f"Bearer {access_token}"},
        files={key: (None, value) for key, value in fields.items()},
    )
    response.raise_for_status()
    return response.json()


async def publish_run_to_spotteron(run_id: int) -> None:
    if not settings.SPOTTERON_TOKEN:
        logger.info("Spotteron token not configured — skipping import for run %s", run_id)
        return

    async with AsyncSessionLocal() as db:
        run = await db.get(Run, run_id)
        if run is None:
            logger.warning("Spotteron import skipped — run %s not found", run_id)
            return
        if run.spotteron_activity_id is not None:
            logger.info(
                "Spotteron import skipped — run %s already has activity %s",
                run_id,
                run.spotteron_activity_id,
            )
            return

        geometry = route_linestring(run.route)
        start = activity_start(run.date, run.starting_time)
        end = activity_end(run.date)
        if geometry is None or start is None or end is None:
            logger.warning(
                "Spotteron import skipped — run %s is missing a route or start time",
                run_id,
            )
            return

        fields = spotteron_form_fields(
            run_id=run.id,
            title=run.run_name or "Cityzens run",
            description=run.run_description or "",
            city=run.city or "",
            start=start,
            end=end,
            geometry=geometry,
        )
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                payload = await import_activity(client, fields)
        except httpx.HTTPStatusError as exc:
            logger.exception(
                "Spotteron import failed for run %s: %s %s",
                run_id,
                exc.response.status_code,
                exc.response.text,
            )
            return
        except httpx.HTTPError:
            logger.exception("Spotteron import failed for run %s", run_id)
            return
        except ValueError:
            logger.exception("Spotteron import for run %s returned a non-JSON body", run_id)
            return

        activity_id = parse_spotteron_activity_id(payload)
        if activity_id is None:
            logger.warning(
                "Spotteron import for run %s succeeded but no activity id was returned: %s",
                run_id,
                payload,
            )
            return

        run.spotteron_activity_id = activity_id
        await db.commit()
        logger.info("Run %s sent to Spotteron as activity %s", run_id, activity_id)
