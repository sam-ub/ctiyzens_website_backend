"""Find a named place, summarise the AirBeam data inside it, and list it."""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from app.modules.ai_assistant.tools import (
    ToolContext,
    ToolInputError,
    ToolResult,
    optional_date,
    tool_spec,
)
from app.modules.aircast_sessions.schemas import TimeOfDay
from app.modules.places import repository as places_repository
from app.modules.places import service as places_service
from app.modules.places.nominatim import POINT_RADIUS_M
from app.modules.places.schemas import PlaceDataOut, PlaceSessionOut, SessionSource

MAX_CANDIDATES = 5
LISTED_SESSIONS = 8
LIST_PAGE = 30
HIGHEST_SESSIONS = 3
ALL_SESSIONS = 100_000


def searched_as(radius_m: int | None) -> str:
    if radius_m is None:
        return "its outline"
    if radius_m == POINT_RADIUS_M:
        return f"a {radius_m} m circle (OpenStreetMap only has a point for it)"
    return f"a {radius_m} m band either side (it is a street or path)"


def _session(session: PlaceSessionOut) -> dict[str, Any]:
    return {
        "session_id": session.session_id,
        "title": session.title,
        "start": session.start_time_local.isoformat(timespec="minutes")
        if session.start_time_local
        else None,
        "time_of_day": session.time_of_day,
        "run_id": session.run_id,
        "run_name": session.run_name,
        "readings_inside": session.readings_inside,
        "pm2_5_mean": session.pm2_5_mean,
        "pm2_5_max": session.pm2_5_max,
        "share_above_who": session.share_above_who,
    }


async def find_place(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    name = str(args.get("name") or "").strip()
    if not name:
        raise ToolInputError("name is required.")
    country = str(args.get("country_code") or "").strip().lower() or None
    places = (await places_service.find_places(ctx.db, name, country_code=country))[:MAX_CANDIDATES]

    candidates = []
    for place in places:
        rows = await places_repository.session_stats_in_place(
            ctx.db,
            place.id,
            date_from=None,
            date_to=None,
            time_of_day=None,
            source=SessionSource.ALL,
        )
        candidates.append(
            {
                "place_id": place.id,
                "name": place.name,
                "display_name": place.display_name,
                "kind": place.kind,
                "searched_as": searched_as(place.radius_m),
                "sessions_with_data": len(rows),
            }
        )
    return {"query": name, "candidates": candidates}, f"Looked up “{name}”"


async def _all_place_data(ctx: ToolContext, args: dict[str, Any]) -> PlaceDataOut:
    """place_data for the model's place_id and filters, with every session."""
    try:
        place_id = int(args["place_id"])
        time_of_day = TimeOfDay(args["time_of_day"]) if args.get("time_of_day") else None
        source = SessionSource(args.get("source") or SessionSource.ALL)
    except (KeyError, TypeError, ValueError) as exc:
        raise ToolInputError(
            "place_id is required; time_of_day is morning/day/evening/night; "
            "source is all/runs/personal."
        ) from exc
    return await places_service.place_data(
        ctx.db,
        place_id,
        date_from=optional_date(args, "date_from"),
        date_to=optional_date(args, "date_to"),
        time_of_day=time_of_day,
        source=source,
        sessions_limit=ALL_SESSIONS,
    )


async def place_data(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    data = await _all_place_data(ctx, args)
    highest = sorted(data.sessions, key=lambda session: session.pm2_5_mean, reverse=True)
    listed = min(LISTED_SESSIONS, data.total_sessions)
    return (
        {
            "place": {
                "place_id": data.place.id,
                "name": data.place.name,
                "display_name": data.place.display_name,
                "searched_as": searched_as(data.place.radius_m),
            },
            "filters": {
                "date_from": data.date_from,
                "date_to": data.date_to,
                "time_of_day": data.time_of_day,
                "source": data.source,
            },
            "who_pm2_5_24h_guideline": data.who_pm2_5_guideline,
            "summary": data.summary.model_dump(mode="json"),
            "by_time_of_day": [band.model_dump(mode="json") for band in data.by_time_of_day],
            "newest_sessions": [_session(session) for session in data.sessions[:LISTED_SESSIONS]],
            "highest_sessions": [_session(session) for session in highest[:HIGHEST_SESSIONS]],
            "total_sessions": data.total_sessions,
            "note": f"newest_sessions shows {listed} of {data.total_sessions}. "
            "list_in_place lists every session, or every run, inside this place.",
        },
        f"Checked the data inside {data.place.name}",
    )


async def list_in_place(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    what = str(args.get("what") or "sessions")
    if what not in ("sessions", "runs"):
        raise ToolInputError("what is sessions or runs.")
    try:
        offset = max(int(args.get("offset") or 0), 0)
    except (TypeError, ValueError) as exc:
        raise ToolInputError("offset is a whole number.") from exc

    data = await _all_place_data(ctx, args)
    if what == "sessions":
        rows = [_session(session) for session in data.sessions]
    else:
        rows = _runs_in(data.sessions)
    page = rows[offset : offset + LIST_PAGE]
    return (
        {
            "place": {"place_id": data.place.id, "name": data.place.name},
            "what": what,
            "total": len(rows),
            "offset": offset,
            what: page,
            "more": offset + len(page) < len(rows),
            # Runs only: sessions recorded outside any run aren't in the runs list.
            "personal_sessions": data.summary.personal_sessions if what == "runs" else None,
        },
        f"Listed the {what} inside {data.place.name}",
    )


def _runs_in(sessions: list[PlaceSessionOut]) -> list[dict[str, Any]]:
    """Runs that passed through the place, newest first, from their sessions there."""
    by_run: dict[int, list[PlaceSessionOut]] = defaultdict(list)
    for session in sessions:
        if session.run_id is not None:
            by_run[session.run_id].append(session)
    runs = []
    for run_id, run_sessions in by_run.items():
        starts = [session.start_time_local for session in run_sessions if session.start_time_local]
        means = [session.pm2_5_mean for session in run_sessions]
        runs.append(
            {
                "run_id": run_id,
                "run_name": run_sessions[0].run_name,
                "date": min(starts).date().isoformat() if starts else None,
                "sessions_inside": len(run_sessions),
                "readings_inside": sum(session.readings_inside for session in run_sessions),
                # Each session counts once, as in place_data.
                "pm2_5_mean": round(sum(means) / len(means), 1),
            }
        )
    return sorted(runs, key=lambda run: run["date"] or "", reverse=True)


TOOLS = [
    (
        tool_spec(
            "find_place",
            "Find a place the user named (local government, district, neighbourhood, "
            "street, landmark) and how many sessions have data inside it. Always use "
            "this for a named place; never guess coordinates. Several candidates mean "
            "the name is ambiguous.",
            {
                "name": {
                    "type": "string",
                    "description": "The place, spelled correctly, with its city: 'Ikeja, Lagos'.",
                },
                "country_code": {
                    "type": "string",
                    "description": "ISO 3166-1 alpha-2 code of the country, e.g. 'ng', 'ke'.",
                },
            },
            ["name"],
        ),
        find_place,
    ),
    (
        tool_spec(
            "place_data",
            "AirBeam PM2.5 inside a place found with find_place: only readings inside it "
            "count, each session counts once, split by time of day, with an evidence level "
            "(none / thin / strong) on every figure.",
            {
                "place_id": {"type": "integer"},
                "date_from": {"type": "string", "description": "Inclusive, YYYY-MM-DD."},
                "date_to": {"type": "string", "description": "Inclusive, YYYY-MM-DD."},
                "time_of_day": {
                    "type": "string",
                    "enum": [band.value for band in TimeOfDay],
                    "description": "morning 06-10, day 10-16, evening 16-20, night 20-06 (session start).",
                },
                "source": {
                    "type": "string",
                    "enum": [source.value for source in SessionSource],
                    "description": "runs: organised runs only; personal: recordings outside runs.",
                },
            },
            ["place_id"],
        ),
        place_data,
    ),
    (
        tool_spec(
            "list_in_place",
            "List every session, or every run, with readings inside a place found with "
            "find_place, newest first, 30 at a time (use offset for more). Runs are "
            "grouped from their sessions inside the place. Use it whenever the user "
            "asks which or all sessions or runs were in a place.",
            {
                "place_id": {"type": "integer"},
                "what": {"type": "string", "enum": ["sessions", "runs"]},
                "offset": {"type": "integer", "description": "Skip this many; 0 first."},
                "date_from": {"type": "string", "description": "Inclusive, YYYY-MM-DD."},
                "date_to": {"type": "string", "description": "Inclusive, YYYY-MM-DD."},
                "time_of_day": {
                    "type": "string",
                    "enum": [band.value for band in TimeOfDay],
                },
                "source": {
                    "type": "string",
                    "enum": [source.value for source in SessionSource],
                },
            },
            ["place_id", "what"],
        ),
        list_in_place,
    ),
]
