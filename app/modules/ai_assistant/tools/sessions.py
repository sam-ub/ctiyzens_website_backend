"""AirBeam sessions in a city, organised runs and personal recordings alike."""
from __future__ import annotations

import datetime
from typing import Any

from app.modules.ai_assistant.tools import (
    ToolContext,
    ToolInputError,
    ToolResult,
    optional_date,
    tool_spec,
)
from app.modules.aircast_sessions import service as sessions_service
from app.modules.aircast_sessions.schemas import TimeOfDay

LISTED_SESSIONS = 20
DEFAULT_DAYS = 365


async def search_sessions(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    city = str(args.get("city") or "").strip()
    if not city:
        raise ToolInputError("city is required.")
    try:
        time_of_day = TimeOfDay(args["time_of_day"]) if args.get("time_of_day") else None
    except ValueError as exc:
        raise ToolInputError("time_of_day is morning/day/evening/night.") from exc
    today = datetime.datetime.now(datetime.UTC).date()
    date_to = optional_date(args, "date_to") or today
    date_from = optional_date(args, "date_from") or date_to - datetime.timedelta(days=DEFAULT_DAYS)

    found = await sessions_service.list_sessions(
        ctx.db,
        city=city,
        date_from=date_from,
        date_to=date_to,
        time_of_day=time_of_day,
        limit=LISTED_SESSIONS,
        offset=0,
    )
    return (
        {
            "city": city,
            "date_from": date_from,
            "date_to": date_to,
            "time_of_day": time_of_day,
            "total": found.total,
            "newest_sessions": [
                {
                    "session_id": session.id,
                    "title": session.title,
                    "start": session.start_time_local.isoformat(timespec="minutes")
                    if session.start_time_local
                    else None,
                    "run_id": session.run_id,
                    "readings": session.measurements_count,
                    # The whole session, as AirCasting averaged it.
                    "pm2_5_average": session.pm2_5_average_value,
                }
                for session in found.sessions
            ],
        },
        f"Searched sessions in {city.title()}",
    )


TOOLS = [
    (
        tool_spec(
            "search_sessions",
            "AirBeam sessions in a city and date range, newest first, organised-run sessions "
            "and personal recordings (run_id null) alike. Defaults to the last 12 months.",
            {
                "city": {"type": "string", "description": "City name, e.g. 'Lagos'."},
                "date_from": {"type": "string", "description": "Inclusive, YYYY-MM-DD."},
                "date_to": {"type": "string", "description": "Inclusive, YYYY-MM-DD."},
                "time_of_day": {
                    "type": "string",
                    "enum": [band.value for band in TimeOfDay],
                },
            },
            ["city"],
        ),
        search_sessions,
    ),
]
