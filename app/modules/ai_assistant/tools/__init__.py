"""
The data agent's tools. Each module exposes TOOLS: (spec, handler) pairs.

A spec is the OpenAI-style function definition the model reads. A handler
takes the tool context and the model's arguments and returns
(result, step): the JSON-able result the model reads back, and a short line
for the UI ("Looked up Ikeja"). Handlers only read data; numbers come from
the same services as the portal, so what the agent says matches what the
portal shows.
"""
from __future__ import annotations

import datetime
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models.user import User

logger = logging.getLogger(__name__)


@dataclass
class ToolContext:
    db: AsyncSession
    user: User


ToolResult = tuple[dict[str, Any], str | None]
Handler = Callable[[ToolContext, dict[str, Any]], Awaitable[ToolResult]]


class ToolInputError(ValueError):
    """The model passed arguments the tool can't use; it is told and can retry."""


def tool_spec(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


def optional_date(args: dict[str, Any], key: str) -> datetime.date | None:
    value = args.get(key)
    if value in (None, ""):
        return None
    try:
        return datetime.date.fromisoformat(str(value))
    except ValueError as exc:
        raise ToolInputError(f"{key} must be a YYYY-MM-DD date.") from exc


def _registry() -> dict[str, tuple[dict, Handler]]:
    # Imported here so the tool modules can import this one for helpers.
    from app.modules.ai_assistant.tools import coverage, places, runs, sessions

    entries = [*coverage.TOOLS, *places.TOOLS, *sessions.TOOLS, *runs.TOOLS]
    return {spec["function"]["name"]: (spec, handler) for spec, handler in entries}


def tool_specs() -> list[dict]:
    return [spec for spec, _ in _registry().values()]


async def run_tool(ctx: ToolContext, name: str, args: dict[str, Any]) -> ToolResult:
    entry = _registry().get(name)
    if entry is None:
        return {"error": f"There is no tool called {name}."}, None
    _, handler = entry
    try:
        return await handler(ctx, args)
    except (ToolInputError, AppError) as exc:
        message = exc.detail if isinstance(exc, AppError) else str(exc)
        return {"error": message}, None
    except Exception:
        logger.exception("Data agent tool %s failed with %r", name, args)
        # A failed statement leaves the transaction unusable for later tools.
        await ctx.db.rollback()
        return {"error": "That lookup failed. Try a different approach."}, None
