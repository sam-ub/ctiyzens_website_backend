"""Draft an insight-brief narrative from a facts pack using Groq."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

import httpx

from app.core.config import settings
from app.core.exceptions import ServiceUnavailableError
from app.modules.runs.schemas import BriefFactsOut, BriefNarrative

logger = logging.getLogger(__name__)

GROQ_TIMEOUT_S = 60.0
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
RETRYABLE_STATUSES = {429, 500, 502, 503}
MAX_ATTEMPTS = 3
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _model() -> str:
    return settings.GROQ_MODEL.strip() or "openai/gpt-oss-120b"


def _prompt(facts: BriefFactsOut) -> str:
    pack = facts.model_dump(mode="json")
    for sensor in pack["air_quality"]["sensors"]:
        # The sampled points are for charts and maps. Per-sensor statistics
        # are enough for drafting and keep the prompt compact.
        sensor.pop("readings", None)
    pack.pop("run_image", None)
    observations = pack["observations"]
    observations.pop("photo_urls", None)
    for group in ("positive_highlights", "negative_highlights"):
        for highlight in observations.get(group, []):
            highlight.pop("image_url", None)
    return (
        "You write Cityzens insight briefs for decision makers after a "
        "community air-quality activation run.\n\n"
        "The run_name and run_description are the primary source for why this "
        "activation happened, the question it asked, who it was for, and any "
        "project framing. Treat them as the organiser's own brief. Do not "
        "ignore them.\n\n"
        "Use numeric facts only from the JSON facts pack below. Never invent "
        "PM2.5 values, counts, times, or locations. If air_quality.has_data is "
        "false, say air data was not available and lean on the description and "
        "observations. If observations.has_data is false, say so. If heat.has_data "
        "is true, you may cite its temperature and humidity. If it is false, do "
        "not mention heat.\n\n"
        "This is a concise evidence brief, not a campaign article. Keep the "
        "introduction short, synthesise the cross-sensor evidence, and make "
        "recommendations specific and actionable. Do not narrate the "
        "methodology counts; the report presents those as verified facts.\n\n"
        "Tone: short, plain, stakeholder-facing. No hashtags. No markdown.\n"
        "Return JSON only, matching this shape:\n"
        "{\n"
        '  "headline": "one sentence, max 160 characters",\n'
        '  "what_we_did": "1-2 short paragraphs on the activation, using the '
        'run name and description",\n'
        '  "findings": ["3 evidence-based findings"],\n'
        '  "lived_experience": "what people noticed on the ground",\n'
        '  "recommendations": ["3 concrete, local recommendations"],\n'
        '  "ask": "one clear next step or request for the reader"\n'
        "}\n\n"
        f"Facts pack:\n{json.dumps(pack, ensure_ascii=False)}"
    )


def _extract_text(payload: dict[str, Any]) -> str:
    choices = payload.get("choices") or []
    if not choices:
        raise ServiceUnavailableError("The insight draft came back empty.")
    message = (choices[0] or {}).get("message") or {}
    text = str(message.get("content") or "").strip()
    if not text:
        raise ServiceUnavailableError("The insight draft came back empty.")
    return _FENCE_RE.sub("", text).strip()


async def draft_narrative(facts: BriefFactsOut) -> BriefNarrative:
    api_key = settings.GROQ_API_KEY.strip() or settings.LLM_API_KEY.strip()
    if not api_key:
        raise ServiceUnavailableError(
            "Groq is not configured. Set GROQ_API_KEY on the server."
        )

    body = {
        "model": _model(),
        "messages": [{"role": "user", "content": _prompt(facts)}],
        "temperature": 0.3,
        "response_format": {"type": "json_object"},
    }
    response: httpx.Response | None = None
    try:
        async with httpx.AsyncClient(timeout=GROQ_TIMEOUT_S) as client:
            for attempt in range(1, MAX_ATTEMPTS + 1):
                try:
                    response = await client.post(
                        GROQ_CHAT_URL,
                        headers={
                            "authorization": f"Bearer {api_key}",
                            "content-type": "application/json",
                        },
                        json=body,
                    )
                except httpx.TimeoutException as exc:
                    if attempt == MAX_ATTEMPTS:
                        raise ServiceUnavailableError(
                            "The insight draft timed out. Try again."
                        ) from exc
                    await asyncio.sleep(2 ** (attempt - 1))
                    continue
                if (
                    response.status_code in RETRYABLE_STATUSES
                    and attempt < MAX_ATTEMPTS
                ):
                    logger.warning(
                        "Groq returned %s (attempt %s/%s): %s",
                        response.status_code,
                        attempt,
                        MAX_ATTEMPTS,
                        response.text[:500],
                    )
                    await asyncio.sleep(2 ** (attempt - 1))
                    continue
                break
    except httpx.HTTPError as exc:
        logger.exception("Groq request failed")
        raise ServiceUnavailableError(
            "The insight draft service is unavailable."
        ) from exc

    if response is None:
        raise ServiceUnavailableError("The insight draft service is unavailable.")

    if response.status_code >= 400:
        logger.error(
            "Groq returned %s: %s",
            response.status_code,
            response.text[:2000],
        )
        if response.status_code in RETRYABLE_STATUSES:
            raise ServiceUnavailableError(
                "The insight draft service is busy. Try again in a moment."
            )
        raise ServiceUnavailableError(
            "The insight draft service rejected the request."
        )

    try:
        parsed = json.loads(_extract_text(response.json()))
        return BriefNarrative.model_validate(parsed)
    except (ValueError, TypeError, KeyError) as exc:
        logger.exception("Could not parse Groq brief JSON")
        raise ServiceUnavailableError(
            "The insight draft was not usable. Try again."
        ) from exc
