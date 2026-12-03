"""
The report's plain-language explanation, written by the model from the
report's own figures and nothing else.

The model gets a compact list of the figures and writes through one tool, so
the answer has a fixed shape. Every number in what it writes is checked
against the figures; an answer with a number that isn't there is retried once
and otherwise replaced by a plain template, so the page never shows an
invented figure. Explanations are cached per area and language.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import re
from collections import OrderedDict
from typing import Any

from app.core.exceptions import ServiceUnavailableError
from app.modules.ai_assistant import llm
from app.modules.ai_assistant.tools import tool_spec
from app.modules.detty_december.schemas import InsightOut, InsightSectionOut, ReportOut

logger = logging.getLogger(__name__)

CACHE_SIZE = 400
_cache: OrderedDict[str, InsightOut] = OrderedDict()
LANGUAGES = {"en": "English", "es": "Spanish", "fr": "French"}

WRITE_SPEC = tool_spec(
    "write_explanation",
    "Deliver the explanation of the area report. Call exactly once.",
    {
        "headline": {"type": "string", "description": "One sentence, at most 16 words."},
        "sections": {
            "type": "array",
            "description": "Exactly four sections, in this order: heat, air quality, "
            "how it compares with Lagos, what it could mean for people.",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "body": {"type": "string", "description": "2-4 plain sentences."},
                },
                "required": ["title", "body"],
                "additionalProperties": False,
            },
        },
        "caveats": {"type": "array", "items": {"type": "string"}},
    },
    ["headline", "sections"],
)

SYSTEM = """You explain climate data about one area of Lagos, Nigeria, to the public, \
for the Cityzens "Detty December" programme (Detty December is Lagos's festive season).

Rules:
- Use ONLY the figures in the FACTS message. Never add a number, place, cause or \
statistic that is not in it. You may round a figure to fewer decimals.
- Land surface temperature (LST) is how hot the ground and roofs get, from satellite \
images; each year is a single snapshot, so the gap to the Lagos average is more \
reliable than the change between years. Say so if you discuss the change.
- Air temperature changes slowly; small changes still matter.
- PM2.5 and PM10 are fine particles in the air, in µg/m³. The WHO daily guidelines \
are 15 (PM2.5) and 45 (PM10).
- If a site is marked unusual, say its readings are far above every other site and \
should be treated with caution; do not build conclusions on it.
- If sites are "nearby" rather than inside the area, say they are nearby, with the distance.
- Be clear and warm, never alarmist. Plain sentences, no markdown, no lists.
- Write in {language}.
Finish by calling write_explanation."""


def _r(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(value, digits)


def facts(report: ReportOut) -> dict[str, Any]:
    """The figures the model may use, compact and rounded."""

    def layer(out) -> dict[str, Any]:
        years = {
            str(y.year): {
                "area_mean": _r(y.mean),
                "area_max": _r(y.max),
                "lagos_mean": _r(y.lagos_mean),
                "vs_lagos": _r(y.vs_lagos),
                "percent_of_lagos_cooler": _r(y.share_of_lagos_cooler * 100, 0),
            }
            for y in out.years
            if y is not None
        }
        info: dict[str, Any] = {"unit": "°C", "years": years, "change_first_to_last_year": _r(out.change)}
        info["average_gap_vs_lagos"] = _r(out.mean_vs_lagos)
        if out.rank_latest:
            info["rank_among_lgas_latest_year"] = f"{out.rank_latest.rank} of {out.rank_latest.of} (1 = hottest)"
        if out.single_cell:
            info["note"] = "area smaller than one grid cell; the cell under it is used"
        return info

    sites = []
    for s in report.sites:
        site: dict[str, Any] = {
            "name": s.name,
            "inside_area": s.inside,
            "days_measured": s.days,
            "period": f"{s.first_day} to {s.last_day}",
            "pm25_mean": s.pm25_mean,
            "pm10_mean": s.pm10_mean,
            "december_2025_pm25": s.december_pm25,
            "rest_of_period_pm25": s.rest_pm25,
            "days_pm25_over_who": s.days_over_who_pm25,
            "worst_month": f"{s.worst_month.month} ({s.worst_month.pm25})" if s.worst_month else None,
        }
        if s.distance_km is not None:
            site["distance_km"] = s.distance_km
        if s.unusual:
            site["unusual"] = "readings far above every other site; treat with caution"
        sites.append(site)

    out: dict[str, Any] = {
        "area": {
            "name": report.area.name,
            "kind": report.area.kind.value,
            "size_km2": _r(report.area.area_km2),
            "percent_inside_lagos_state": _r(report.area.share_in_lagos * 100, 0),
        },
        "land_surface_temperature": layer(report.lst),
        "air_temperature": layer(report.air),
        "air_quality_sites": {"scope": report.sites_scope, "sites": sites},
    }
    if report.observations is not None:
        out["cityzens_observations"] = {
            "total": report.observations.total,
            "positive": {f.label: f.count for f in report.observations.positive[:5]},
            "negative": {f.label: f.count for f in report.observations.negative[:5]},
        }
    return out


# ------------------------------------------------------------------ number check

_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:[.,]\d+)?")


def _allowed_numbers(value: Any, into: set[float]) -> None:
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        for digits in (0, 1, 2):
            into.add(round(abs(float(value)), digits))
    elif isinstance(value, str):
        for match in _NUMBER.findall(value):
            _allowed_numbers(float(match.replace(",", ".")), into)
    elif isinstance(value, dict):
        for key, item in value.items():
            _allowed_numbers(key, into)
            _allowed_numbers(item, into)
    elif isinstance(value, list):
        for item in value:
            _allowed_numbers(item, into)


def unsupported_numbers(text: str, figures: dict[str, Any]) -> list[str]:
    """Numbers in `text` that are not (a rounding of) a figure. Small whole
    numbers (counts in words like "two sites", "3 of them") and the WHO
    guideline values are always allowed."""
    allowed: set[float] = {15.0, 45.0}
    _allowed_numbers(figures, allowed)
    bad = []
    for match in _NUMBER.findall(text):
        number = abs(float(match.replace(",", ".")))
        if number.is_integer() and number <= 12:
            continue
        candidates = {round(number, 0), round(number, 1), round(number, 2), number}
        if not candidates & allowed and not any(abs(number - a) <= 0.051 for a in allowed):
            bad.append(match)
    return bad


# ------------------------------------------------------------------ template


def template(report: ReportOut) -> InsightOut:
    """Plain wording from the figures, used when the model is unavailable."""
    sections = []
    latest = next((y for y in reversed(report.lst.years) if y), None)
    headline = f"{report.area.name}: heat and air quality at a glance"
    if latest:
        direction = "above" if latest.vs_lagos >= 0 else "below"
        headline = (
            f"{report.area.name}: ground surface {latest.mean:.1f} °C in {latest.year}, "
            f"{abs(latest.vs_lagos):.1f} °C {direction} the Lagos average"
        )
        sections.append(
            InsightSectionOut(
                title="Heat",
                body=(
                    f"In {latest.year} the ground surface here averaged {latest.mean:.1f} °C, against "
                    f"{latest.lagos_mean:.1f} °C for Lagos as a whole. About "
                    f"{latest.share_of_lagos_cooler * 100:.0f}% of Lagos was cooler."
                ),
            )
        )
    air_latest = next((y for y in reversed(report.air.years) if y), None)
    air_first = next((y for y in report.air.years if y), None)
    if air_latest and air_first and air_latest is not air_first:
        sections.append(
            InsightSectionOut(
                title="Air temperature",
                body=(
                    f"Average air temperature was {air_first.mean:.1f} °C in {air_first.year} and "
                    f"{air_latest.mean:.1f} °C in {air_latest.year}."
                ),
            )
        )
    usable = [s for s in report.sites if not s.unusual and s.pm25_mean is not None]
    if usable:
        s = usable[0]
        where = "in this area" if s.inside else f"{s.distance_km} km away"
        december = (
            f" In December 2025 it averaged {s.december_pm25} µg/m³." if s.december_pm25 is not None else ""
        )
        sections.append(
            InsightSectionOut(
                title="Air quality",
                body=f"At {s.name} ({where}) PM2.5 averaged {s.pm25_mean} µg/m³ over {s.days} days.{december} "
                f"The WHO daily guideline is {report.who_pm25:g}.",
            )
        )
    caveats = [f"{s.name}: readings far above every other site; treat with caution." for s in report.sites if s.unusual]
    return InsightOut(
        headline=headline,
        sections=sections,
        caveats=caveats,
        source="template",
        generated_at=datetime.datetime.now(datetime.UTC),
    )


# ------------------------------------------------------------------ model


def cache_key(report: ReportOut, locale: str) -> str:
    area = report.area
    ident = area.id or hashlib.sha1(json.dumps(area.geometry, sort_keys=True).encode()).hexdigest()
    return f"{area.kind.value}:{ident}:{area.radius_m}:{locale}"


def cached(report: ReportOut, locale: str) -> InsightOut | None:
    key = cache_key(report, locale)
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    return None


def _parse(message: dict[str, Any]) -> dict[str, Any] | None:
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        if function.get("name") != "write_explanation":
            continue
        raw = function.get("arguments") or "{}"
        try:
            args = json.loads(raw) if isinstance(raw, str) else raw
        except json.JSONDecodeError:
            return None
        return args if isinstance(args, dict) else None
    return None


def _clean(text: Any, limit: int) -> str:
    value = re.sub(r"\*\*(.+?)\*\*", r"\1", str(text or "")).strip()
    return value[:limit]


async def explain(report: ReportOut, locale: str = "en") -> InsightOut:
    hit = cached(report, locale)
    if hit:
        return hit
    figures = facts(report)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM.replace("{language}", LANGUAGES.get(locale, "English"))},
        {"role": "user", "content": "FACTS\n" + json.dumps(figures, ensure_ascii=False)},
    ]
    result: InsightOut | None = None
    for attempt in range(2):
        try:
            message = await llm.complete(messages, [WRITE_SPEC], require="write_explanation")
        except ServiceUnavailableError:
            logger.warning("Detty December insight: model unavailable, using the template")
            break
        args = _parse(message)
        if not args:
            continue
        sections = [
            InsightSectionOut(title=_clean(s.get("title"), 80), body=_clean(s.get("body"), 900))
            for s in (args.get("sections") or [])[:4]
            if isinstance(s, dict) and str(s.get("body") or "").strip()
        ]
        candidate = InsightOut(
            headline=_clean(args.get("headline"), 200),
            sections=sections,
            caveats=[_clean(c, 300) for c in (args.get("caveats") or [])[:4] if str(c).strip()],
            source="ai",
            generated_at=datetime.datetime.now(datetime.UTC),
        )
        text = " ".join([candidate.headline, *(s.body for s in sections), *candidate.caveats])
        bad = unsupported_numbers(text, figures)
        if candidate.headline and sections and not bad:
            result = candidate
            break
        logger.warning("Detty December insight attempt %s used unsupported numbers: %s", attempt + 1, bad)
        messages.append({"role": "assistant", "content": json.dumps(args, ensure_ascii=False)})
        messages.append(
            {
                "role": "user",
                "content": "These numbers are not in FACTS: "
                + ", ".join(bad or ["(missing headline or sections)"])
                + ". Rewrite using only figures from FACTS, and call write_explanation.",
            }
        )
    if result is None:
        return template(report)
    key = cache_key(report, locale)
    _cache[key] = result
    while len(_cache) > CACHE_SIZE:
        _cache.popitem(last=False)
    return result
