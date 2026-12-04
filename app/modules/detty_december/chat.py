"""
The Detty December chatbot: answers questions about this dataset only.

A short tool-calling loop over the in-memory dataset (no database except the
cached observations), in the same shape as the data agent
(app.modules.ai_assistant.agent): the model looks figures up with tools and
finishes by calling `reply`. Anything outside the dataset is declined.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.core.exceptions import AppError, ServiceUnavailableError
from app.modules.ai_assistant import llm
from app.modules.ai_assistant.tools import tool_spec
from app.modules.detty_december import areas, report
from app.modules.detty_december.dataset import YEARS, Dataset
from app.modules.detty_december.insight import LANGUAGES, facts
from app.modules.detty_december.schemas import (
    AreaQuery,
    ChatAction,
    ChatReplyOut,
    ChatRequest,
    ReportOut,
)

logger = logging.getLogger(__name__)

MAX_TURNS = 6
MAX_ACTIONS = 3
MAX_SUGGESTIONS = 3
GAVE_UP = "I couldn't work that out from the Detty December data. Try asking about one LGA, place or air-quality site."

SYSTEM = """You are the guide to the Cityzens "Detty December" explorer: open data about \
heat and air quality in Lagos State, Nigeria. Detty December is Lagos's festive season.

The data, and the only things you may talk about:
- Land surface temperature (LST, how hot the ground and roofs get, 30 m detail) and \
average air temperature, for {years}, across Lagos State and its 20 LGAs. Each LST \
year is one satellite snapshot, so compare areas with the Lagos average rather than \
reading too much into change between years.
- {sites} air-quality monitors (PM1, PM2.5, PM10 in µg/m³), mostly July 2025 to July \
2026, at transport hubs, estates and parks. WHO daily guidelines: PM2.5 15, PM10 45. \
Some sites are flagged unusual: their readings are far above every other site; mention \
that whenever you use them.
- Cityzens app observations (what people tagged as positive or negative).

Rules:
- Get every figure from a tool. Never guess or use outside knowledge for numbers, \
causes, health advice or events. If the data can't answer, say so kindly and suggest \
what it can answer.
- Decline anything unrelated to this data (other cities, general questions, coding, \
opinions) in one friendly sentence.
- Short answers: 1-4 plain sentences, no markdown. Round sensibly (one decimal).
- Write in {language}.
- When an answer is about an LGA, site or place, add an action so the visitor can open \
its report (use the kind and id the tool gave you).
Finish every answer by calling reply exactly once."""

REPLY_SPEC = tool_spec(
    "reply",
    "Finish the turn with the answer, up to 3 buttons that open a report, and up to 3 follow-up questions.",
    {
        "message": {"type": "string"},
        "actions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["open_lga", "open_site", "open_place"]},
                    "id": {"type": "string"},
                    "label": {"type": "string"},
                },
                "required": ["kind", "id", "label"],
                "additionalProperties": False,
            },
        },
        "suggestions": {"type": "array", "items": {"type": "string"}},
    },
    ["message"],
)

TOOLS = [
    tool_spec("lagos_overview", "Lagos-wide temperatures per year, the hottest and coolest LGAs, and the monitors.", {}, []),
    tool_spec(
        "rank_lgas",
        "Rank the 20 LGAs by average temperature in one year.",
        {
            "layer": {"type": "string", "enum": ["lst", "air"], "description": "lst = ground surface, air = air temperature"},
            "year": {"type": "integer", "enum": list(YEARS)},
            "order": {"type": "string", "enum": ["hottest", "coolest"]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 20},
        },
        ["layer"],
    ),
    tool_spec(
        "area_facts",
        "All figures for one LGA, named place or air-quality site: temperatures by year "
        "vs Lagos, air-quality sites inside or nearby, observations.",
        {"name": {"type": "string", "description": "e.g. 'Ikeja', 'Yaba', 'Oshodi Bus Terminal 3'"}},
        ["name"],
    ),
    tool_spec(
        "list_sites",
        "Air-quality monitors with their average PM2.5, highest or lowest first.",
        {"order": {"type": "string", "enum": ["highest", "lowest"]}, "limit": {"type": "integer", "minimum": 1, "maximum": 32}},
        [],
    ),
    tool_spec(
        "site_months",
        "One air-quality site's monthly PM1, PM2.5 and PM10, and its December 2025 figures.",
        {"name": {"type": "string"}},
        ["name"],
    ),
]


class _ToolError(Exception):
    pass


def _r(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


def _find(data: Dataset, name: str, kinds: tuple[str, ...] = ("lga", "place", "site")):
    hits = [hit for hit in areas._local(data, name) if hit.kind in kinds]
    if not hits:
        raise _ToolError(f"Nothing called {name!r} in the dataset.")
    return hits[0]


def _report_for(data: Dataset, kind: str, ident: str, observations) -> ReportOut:
    query = AreaQuery(**{kind: ident})
    area = areas.resolve(data, query)
    return report.build(data, area, observations(area) if observations else None)


def run_tool(data: Dataset, name: str, args: dict[str, Any], observations) -> dict[str, Any]:
    if name == "lagos_overview":
        stats = data.lga_stats
        latest = len(YEARS) - 1
        ranked = sorted(
            (s["lst"][latest]["mean"], data.lgas[i]) for i, s in stats.items() if s["lst"] and s["lst"][latest]
        )
        return {
            "years": {
                str(year): {
                    "lst_lagos_mean": _r(data.lst.lagos[i]["mean"]),
                    "air_lagos_mean": _r(data.air.lagos[i]["mean"]),
                }
                for i, year in enumerate(YEARS)
            },
            "hottest_lgas_2025_lst": [{"id": l.id, "name": l.name, "mean": _r(m)} for m, l in ranked[::-1][:3]],
            "coolest_lgas_2025_lst": [{"id": l.id, "name": l.name, "mean": _r(m)} for m, l in ranked[:3]],
            "air_quality_sites": len(data.sites),
            "unusual_sites": [s.name for s in data.sites.values() if s.unusual],
        }
    if name == "rank_lgas":
        layer = args.get("layer") if args.get("layer") in ("lst", "air") else "lst"
        year = int(args.get("year") or YEARS[-1])
        if year not in YEARS:
            raise _ToolError(f"Years available: {list(YEARS)}")
        index = YEARS.index(year)
        rows = [
            (s[layer][index]["mean"], s[layer][index]["vs_lagos"], data.lgas[i])
            for i, s in data.lga_stats.items()
            if s[layer] and s[layer][index]
        ]
        rows.sort(key=lambda r: r[0], reverse=args.get("order", "hottest") != "coolest")
        limit = max(1, min(20, int(args.get("limit") or 5)))
        return {
            "layer": layer,
            "year": year,
            "lgas": [{"id": l.id, "name": l.name, "mean": _r(m), "vs_lagos": _r(v)} for m, v, l in rows[:limit]],
        }
    if name == "area_facts":
        hit = _find(data, str(args.get("name") or ""))
        out = facts(_report_for(data, hit.kind, hit.id, observations))
        out["open_action"] = {"kind": f"open_{hit.kind}", "id": hit.id}
        return out
    if name == "list_sites":
        rows = [report.site_out(s) for s in data.sites.values()]
        rows = [r for r in rows if r.pm25_mean is not None]
        rows.sort(key=lambda r: r.pm25_mean, reverse=args.get("order", "highest") != "lowest")
        limit = max(1, min(32, int(args.get("limit") or 5)))
        return {
            "sites": [
                {
                    "id": r.id,
                    "name": r.name,
                    "pm25_mean": r.pm25_mean,
                    "days": r.days,
                    "period": f"{r.first_day} to {r.last_day}",
                    **({"unusual": True} if r.unusual else {}),
                }
                for r in rows[:limit]
            ]
        }
    if name == "site_months":
        hit = _find(data, str(args.get("name") or ""), ("site",))
        site = data.sites[hit.id]
        summary = report.site_summary(site, inside=True, distance_km=None)
        return {
            "id": site.id,
            "name": site.name,
            "unusual": site.unusual,
            "december_2025_pm25": summary.december_pm25,
            "rest_pm25": summary.rest_pm25,
            "days_pm25_over_who": summary.days_over_who_pm25,
            "days": summary.days,
            "months": [{"month": m.month, "pm25": m.pm25, "pm10": m.pm10} for m in summary.monthly],
            "open_action": {"kind": "open_site", "id": site.id},
        }
    raise _ToolError(f"Unknown tool {name}")


def _arguments(call: dict[str, Any]) -> dict[str, Any]:
    raw = (call.get("function") or {}).get("arguments") or "{}"
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _plain(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    return re.sub(r"^#{1,6}\s*", "", text, flags=re.MULTILINE).strip()


def _reply(data: Dataset, args: dict[str, Any]) -> ChatReplyOut:
    actions = []
    for item in args.get("actions") or []:
        if not isinstance(item, dict):
            continue
        kind, ident = item.get("kind"), str(item.get("id") or "")
        known = {"open_lga": data.lgas, "open_site": data.sites, "open_place": data.places}.get(kind, {})
        if ident in known:
            label = str(item.get("label") or "").strip()[:60] or "Open report"
            actions.append(ChatAction(kind=kind, id=ident, label=label))
    suggestions = [str(s).strip()[:120] for s in args.get("suggestions") or [] if str(s).strip()]
    return ChatReplyOut(
        message=_plain(str(args.get("message") or "")) or GAVE_UP,
        actions=actions[:MAX_ACTIONS],
        suggestions=list(dict.fromkeys(suggestions))[:MAX_SUGGESTIONS],
    )


async def chat(data: Dataset, request: ChatRequest, observations=None) -> ChatReplyOut:
    system = (
        SYSTEM.replace("{years}", ", ".join(map(str, YEARS)))
        .replace("{sites}", str(len(data.sites)))
        .replace("{language}", LANGUAGES.get(request.locale, "English"))
    )
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    if request.area is not None:
        try:
            area = areas.resolve(data, request.area)
            open_area = report.build(data, area, observations(area) if observations else None)
            messages.append(
                {
                    "role": "system",
                    "content": "The visitor has this area's report open ('here' means it): "
                    + json.dumps(facts(open_area), ensure_ascii=False),
                }
            )
        except AppError:
            pass
    messages += [{"role": t.role, "content": t.content} for t in request.history[-10:]]
    messages.append({"role": "user", "content": request.message})
    tools = [*TOOLS, REPLY_SPEC]

    for turn in range(MAX_TURNS):
        last = turn == MAX_TURNS - 1
        if last:
            messages.append({"role": "system", "content": "Answer now with what you have: call reply."})
        message = await llm.complete(messages, tools, require="reply" if last else None)
        calls = message.get("tool_calls") or []
        if not calls:
            text = str(message.get("content") or "").strip()
            return ChatReplyOut(message=_plain(text)) if text else ChatReplyOut(message=GAVE_UP)
        messages.append({"role": "assistant", "content": message.get("content") or "", "tool_calls": calls})
        for call in calls:
            name = (call.get("function") or {}).get("name") or ""
            args = _arguments(call)
            if name == "reply":
                return _reply(data, args)
            try:
                result = run_tool(data, name, args, observations)
            except (_ToolError, AppError, ValueError, TypeError) as exc:
                result = {"error": str(getattr(exc, "detail", exc))}
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.get("id") or name,
                    "content": json.dumps(result, default=str, ensure_ascii=False),
                }
            )
    logger.warning("Detty December chat gave up: %r", request.message)
    return ChatReplyOut(message=GAVE_UP)


__all__ = ["ServiceUnavailableError", "chat", "run_tool"]
