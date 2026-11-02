"""What data exists, by city."""
from __future__ import annotations

from typing import Any

from app.modules.ai_assistant.tools import ToolContext, ToolResult, tool_spec
from app.modules.aircast_sessions import service as sessions_service

MAX_CITIES = 30


async def data_coverage(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    cities = await sessions_service.list_cities(ctx.db)
    return (
        {
            "cities": [
                {"city": city.label, "sessions": city.sessions} for city in cities[:MAX_CITIES]
            ]
        },
        "Checked which cities have data",
    )


TOOLS = [
    (
        tool_spec(
            "data_coverage",
            "Cities that have AirBeam sessions (organised runs and personal recordings), "
            "busiest first, with session counts. Use it when the user asks what data exists, "
            "or before suggesting options, so you only offer what we have.",
            {},
            [],
        ),
        data_coverage,
    ),
]
