"""Organised runs: find them, and summarise one."""
from __future__ import annotations

import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.aircast import AircastSession
from app.modules.ai_assistant.tools import (
    ToolContext,
    ToolInputError,
    ToolResult,
    optional_date,
    tool_spec,
)
from app.modules.aircast_sessions.repository import city_key
from app.modules.runs import service as runs_service
from app.modules.runs.schemas import RunFilters

LISTED_RUNS = 20
DESCRIPTION_CHARS = 600
LISTED_SNIPPETS = 3
LISTED_TAGS = 5


async def _session_pm25(db: AsyncSession, run_ids: list[int]) -> dict[int, tuple[int, float]]:
    """run id -> (sessions with data, mean of their AirCasting averages)."""
    if not run_ids:
        return {}
    average = AircastSession.pm2_5_average_value
    rows = await db.execute(
        select(AircastSession.run_id, func.count(), func.avg(average))
        .where(AircastSession.run_id.in_(run_ids), average > 0)
        .group_by(AircastSession.run_id)
    )
    return {run_id: (int(count), round(float(mean), 1)) for run_id, count, mean in rows.all()}


async def search_runs(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    city = str(args.get("city") or "").strip()
    keyword = str(args.get("keyword") or "").strip().lower()
    runs = await runs_service.list_runs(
        ctx.db,
        RunFilters(
            from_date=optional_date(args, "date_from"),
            to_date=optional_date(args, "date_to"),
            upcoming=False,
        ),
    )
    # Past runs only: the archive is what has data.
    today = datetime.datetime.now(datetime.UTC).date()
    past = [run for run in runs if run.date is not None and run.date <= today]
    if city:
        past = [run for run in past if run.city and city_key(run.city) == city_key(city)]
    if keyword:
        past = [
            run
            for run in past
            if keyword in f"{run.run_name or ''} {run.run_description or ''}".lower()
        ]
    past.sort(key=lambda run: run.date, reverse=True)
    listed = past[:LISTED_RUNS]
    pm25 = await _session_pm25(ctx.db, [run.id for run in listed])
    return (
        {
            "city": city or None,
            "keyword": keyword or None,
            "total": len(past),
            "newest_runs": [
                {
                    "run_id": run.id,
                    "name": run.run_name,
                    "date": run.date,
                    "city": run.city,
                    "hub": run.hub_name,
                    "participants": run.participant_count,
                    "sessions_with_data": pm25.get(run.id, (0, None))[0],
                    # A quick figure for scanning the list, not the run's own figure.
                    "pm2_5_quick_average": pm25.get(run.id, (0, None))[1],
                }
                for run in listed
            ],
        },
        (
            f"Searched runs{f' in {city.title()}' if city else ''}"
            f"{f' matching “{keyword}”' if keyword else ''}"
        ),
    )


async def run_summary(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    try:
        run_id = int(args["run_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ToolInputError("run_id is required.") from exc
    facts = await runs_service.get_brief_facts(ctx.db, run_id)
    air, observations, heat = facts.air_quality, facts.observations, facts.heat
    description = (facts.run_description or "").strip()
    return (
        {
            "run_id": facts.run_id,
            "name": facts.run_name,
            "description": description[:DESCRIPTION_CHARS] or None,
            "date": facts.date,
            "city": facts.city,
            "hub": facts.hub_name,
            "project": facts.project_name,
            "distance_km": facts.distance_km,
            "participants": facts.participant_count,
            "air_quality": {
                "has_data": air.has_data,
                "sensors": air.sensor_count,
                "readings": air.readings_count,
                "duration_minutes": air.duration_minutes,
                "pm2_5_mean": air.mean_pm2_5,
                "pm2_5_max": air.max_pm2_5,
                "pm2_5_min": air.min_pm2_5,
                "aqi_band": air.aqi_band,
                "per_sensor": [
                    {
                        "session_id": sensor.session_id,
                        "name": sensor.name,
                        "pm2_5_mean": sensor.mean_pm2_5,
                        "pm2_5_max": sensor.max_pm2_5,
                    }
                    for sensor in air.sensors
                    if sensor.has_data
                ],
            },
            "observations": {
                "has_data": observations.has_data,
                "total": observations.total,
                "positive_tags": [tag.model_dump() for tag in observations.positive_tags[:LISTED_TAGS]],
                "negative_tags": [tag.model_dump() for tag in observations.negative_tags[:LISTED_TAGS]],
                "snippets": observations.snippets[:LISTED_SNIPPETS],
            },
            "heat": {
                "has_data": heat.has_data,
                "mean_temperature": heat.mean_temperature,
                "max_temperature": heat.max_temperature,
                "mean_humidity": heat.mean_humidity,
            },
        },
        f"Read the summary of {facts.run_name or f'run {run_id}'}",
    )


TOOLS = [
    (
        tool_spec(
            "search_runs",
            "Past organised runs, newest first, optionally by city, date range and a "
            "keyword in the run's name or description. Each run comes with "
            "pm2_5_quick_average (the mean of its sessions' whole-session averages) for "
            "scanning and ranking, so you rarely need run_summary for every run. For a "
            "run you discuss in detail, quote run_summary's pm2_5_mean instead.",
            {
                "city": {"type": "string", "description": "City name, e.g. 'Nairobi'."},
                "keyword": {
                    "type": "string",
                    "description": "One word to match in run names/descriptions, e.g. 'marathon'.",
                },
                "date_from": {"type": "string", "description": "Inclusive, YYYY-MM-DD."},
                "date_to": {"type": "string", "description": "Inclusive, YYYY-MM-DD."},
            },
            [],
        ),
        search_runs,
    ),
    (
        tool_spec(
            "run_summary",
            "One run's facts: description, PM2.5 across its sensors, what participants "
            "observed, and heat when measured. Use it to explain or compare runs.",
            {"run_id": {"type": "integer"}},
            ["run_id"],
        ),
        run_summary,
    ),
]
