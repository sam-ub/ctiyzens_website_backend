"""
The data agent: a tool-calling loop over the portal's own data services.

Each request is one turn. The client sends the earlier turns as history;
nothing is stored server-side yet. The model looks things up with tools and
finishes by calling `reply`, which carries the message, the cards to open
and follow-up suggestions. When it answers in plain text instead, it is
asked once to put that answer into `reply`. Card ids are checked against
the database before they are returned, so a card can never point at a run
or session that doesn't exist.
"""
from __future__ import annotations

import datetime
import json
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ServiceUnavailableError
from app.models.aircast import AircastSession
from app.models.hub import Hub
from app.models.run import Run
from app.models.user import User
from app.modules.ai_assistant import llm
from app.modules.ai_assistant.prompts import system_prompt
from app.modules.ai_assistant.schemas import (
    CardKind,
    ChatCard,
    ChatReply,
    ChatRequest,
    StarterCard,
    StarterOut,
)
from app.modules.ai_assistant.tools import ToolContext, run_tool, tool_spec, tool_specs
from app.modules.aircast_sessions import service as sessions_service

logger = logging.getLogger(__name__)

# Model turns per request: enough for find_place → place_data → a comparison
# or two → reply, without letting a confused model loop.
MAX_TURNS = 8
HISTORY_TURNS = 12
MAX_CARDS = 4
MAX_SUGGESTIONS = 4
SUGGESTION_CHARS = 120
COMPARE_IDS = (2, 4)

GAVE_UP = (
    "I couldn't finish looking into that. Try a narrower question, such as one "
    "place and one time period."
)
# Sent before the last turn, which must be a reply.
WRAP_UP = (
    "You are out of tool calls for this question. Call reply now with what you "
    "have found, and say plainly what you didn't get to check."
)
# Sent when the model answered in text: the same answer, through reply.
DELIVER = (
    "Now deliver exactly that answer by calling reply: the message as plain "
    "sentences (no markdown, no lists of cards in the text), the runs or "
    "sessions it mentions as cards, and 2-4 suggestions."
)

REPLY_SPEC = tool_spec(
    "reply",
    "Finish the turn: the message to show, cards to open in the portal, and follow-up "
    "suggestions. Call it exactly once, last.",
    {
        "message": {"type": "string"},
        "cards": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": [kind.value for kind in CardKind]},
                    "ids": {"type": "array", "items": {"type": "integer"}},
                    "label": {"type": "string"},
                },
                "required": ["kind", "ids", "label"],
                "additionalProperties": False,
            },
        },
        "suggestions": {"type": "array", "items": {"type": "string"}},
    },
    ["message"],
)


async def _hub_city(db: AsyncSession, user: User) -> str | None:
    if user.hub_id is None:
        return None
    hub = await db.get(Hub, user.hub_id)
    city = (hub.hub_city or "").strip() if hub else ""
    return city or None


async def _existing(db: AsyncSession, column, ids: set[int]) -> set[int]:
    if not ids:
        return set()
    rows = await db.execute(select(column).where(column.in_(ids)))
    return set(rows.scalars().all())


async def _cards(db: AsyncSession, raw: Any) -> list[ChatCard]:
    """The model's cards, minus anything malformed or pointing at a missing id."""
    if not isinstance(raw, list):
        return []
    parsed: list[tuple[CardKind, list[int], str]] = []
    # Bad cards are dropped before the cap, so they can't crowd out good ones.
    for item in raw[: MAX_CARDS * 3]:
        if not isinstance(item, dict):
            continue
        try:
            kind = CardKind(item.get("kind"))
            ids = list(dict.fromkeys(int(value) for value in item.get("ids") or []))
        except (TypeError, ValueError):
            continue
        low, high = (1, 1) if kind in (CardKind.RUN, CardKind.SESSION) else COMPARE_IDS
        if not low <= len(ids) <= high:
            continue
        label = str(item.get("label") or "").strip() or kind.value.replace("_", " ")
        parsed.append((kind, ids, label))

    run_kinds = (CardKind.RUN, CardKind.COMPARE_RUNS)
    run_ids = {i for kind, ids, _ in parsed if kind in run_kinds for i in ids}
    session_ids = {i for kind, ids, _ in parsed if kind not in run_kinds for i in ids}
    runs = await _existing(db, Run.id, run_ids)
    sessions = await _existing(db, AircastSession.id, session_ids)
    return [
        ChatCard(kind=kind, ids=ids, label=label)
        for kind, ids, label in parsed
        if set(ids) <= (runs if kind in run_kinds else sessions)
    ][:MAX_CARDS]


def _suggestions(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    clean = [str(item).strip()[:SUGGESTION_CHARS] for item in raw if str(item).strip()]
    return list(dict.fromkeys(clean))[:MAX_SUGGESTIONS]


async def _reply(db: AsyncSession, args: dict[str, Any], steps: list[str]) -> ChatReply:
    return ChatReply(
        message=plain_text(str(args.get("message") or "")) or GAVE_UP,
        cards=await _cards(db, args.get("cards")),
        suggestions=_suggestions(args.get("suggestions")),
        steps=steps,
    )


def plain_text(text: str) -> str:
    """The portal shows plain text: drop markdown emphasis and heading marks."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.MULTILINE)
    return text.strip()


async def _deliver(
    db: AsyncSession,
    messages: list[dict[str, Any]],
    text: str,
    steps: list[str],
) -> ChatReply:
    """The model answered in text instead of calling reply. Ask it once to put
    that answer into reply, which is where the cards and suggestions come from;
    if it can't, the text alone is still the answer."""
    messages.append({"role": "assistant", "content": text})
    messages.append({"role": "system", "content": DELIVER})
    try:
        message = await llm.complete(messages, [REPLY_SPEC], require="reply")
    except ServiceUnavailableError:
        logger.warning("Data agent could not turn a text answer into a reply")
        message = {}
    for call in message.get("tool_calls") or []:
        if (call.get("function") or {}).get("name") == "reply":
            args = _arguments(call)
            if str(args.get("message") or "").strip():
                return await _reply(db, args, steps)
    return ChatReply(message=plain_text(text), steps=steps)


def _arguments(call: dict[str, Any]) -> dict[str, Any]:
    raw = (call.get("function") or {}).get("arguments") or "{}"
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


async def chat(db: AsyncSession, user: User, request: ChatRequest) -> ChatReply:
    today = datetime.datetime.now(datetime.UTC).date()
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": system_prompt(
                user_name=f"{user.first_name} {user.last_name}".strip(),
                hub_city=await _hub_city(db, user),
                today=today,
            ),
        },
        *({"role": turn.role, "content": turn.content} for turn in request.history[-HISTORY_TURNS:]),
        {"role": "user", "content": request.message},
    ]
    tools = [*tool_specs(), REPLY_SPEC]
    context = ToolContext(db=db, user=user)
    steps: list[str] = []

    for turn in range(MAX_TURNS):
        last_turn = turn == MAX_TURNS - 1
        if last_turn:
            messages.append({"role": "system", "content": WRAP_UP})
        message = await llm.complete(messages, tools, require="reply" if last_turn else None)
        calls = message.get("tool_calls") or []
        if not calls:
            text = str(message.get("content") or "").strip()
            if not text:
                break
            return await _deliver(db, messages, text, steps)

        messages.append({"role": "assistant", "content": message.get("content") or "", "tool_calls": calls})
        for call in calls:
            name = (call.get("function") or {}).get("name") or ""
            args = _arguments(call)
            if name == "reply":
                return await _reply(db, args, steps)
            logger.info("Data agent turn %s: %s %s", turn + 1, name, json.dumps(args, ensure_ascii=False))
            result, step = await run_tool(context, name, args)
            if step:
                steps.append(step)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.get("id") or name,
                    "content": json.dumps(result, default=str, ensure_ascii=False),
                }
            )

    logger.warning("Data agent gave up after %s turns: %r", MAX_TURNS, request.message)
    return ChatReply(message=GAVE_UP, steps=steps)


async def starter(db: AsyncSession, user: User) -> StarterOut:
    """Opening cards for the user's hub city (else the busiest city), no model call."""
    city = await _hub_city(db, user)
    if city is None:
        cities = await sessions_service.list_cities(db)
        city = cities[0].label if cities else None
    if city is None:
        return StarterOut(
            city=None,
            cards=[StarterCard(title="What data do we have?", prompt="What data do we have, and where?")],
        )
    return StarterOut(
        city=city,
        cards=[
            StarterCard(
                title=f"What do we have in {city}?",
                prompt=f"What air quality data do we have in {city}?",
            ),
            StarterCard(
                title="Morning or evening?",
                prompt=f"Is the air in {city} worse in the morning or the evening?",
            ),
            StarterCard(
                title="Latest runs",
                prompt=f"Show me the latest runs in {city} and how they went.",
            ),
            StarterCard(
                title="A neighbourhood",
                prompt=f"I want to look at one neighbourhood in {city}. Help me choose.",
            ),
        ],
    )
