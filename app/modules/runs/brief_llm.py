"""Draft an insight-brief narrative from a facts pack using Gemini."""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from app.core.config import settings
from app.core.exceptions import ServiceUnavailableError
from app.modules.runs.schemas import BriefFactsOut, BriefNarrative

logger = logging.getLogger(__name__)

GEMINI_TIMEOUT_S = 60.0
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _endpoint() -> str:
    model = settings.GEMINI_MODEL.strip() or "gemini-3.6-flash"
    return (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )


def _prompt(facts: BriefFactsOut) -> str:
    pack = facts.model_dump(mode="json")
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
        "observations. If observations.has_data is false, say so.\n\n"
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
    candidates = payload.get("candidates") or []
    if not candidates:
        raise ServiceUnavailableError("The insight draft came back empty.")
    parts = (
        ((candidates[0] or {}).get("content") or {}).get("parts") or []
    )
    texts = [part.get("text", "") for part in parts if isinstance(part, dict)]
    text = "\n".join(texts).strip()
    if not text:
        raise ServiceUnavailableError("The insight draft came back empty.")
    return _FENCE_RE.sub("", text).strip()


async def draft_narrative(facts: BriefFactsOut) -> BriefNarrative:
    api_key = settings.GEMINI_API_KEY.strip()
    if not api_key:
        raise ServiceUnavailableError(
            "Gemini is not configured. Set GEMINI_API_KEY on the server."
        )

    body = {
        "contents": [{"role": "user", "parts": [{"text": _prompt(facts)}]}],
        "generationConfig": {
            "temperature": 0.3,
            "responseMimeType": "application/json",
        },
    }
    try:
        async with httpx.AsyncClient(timeout=GEMINI_TIMEOUT_S) as client:
            response = await client.post(
                _endpoint(),
                headers={
                    "x-goog-api-key": api_key,
                    "content-type": "application/json",
                },
                json=body,
            )
    except httpx.TimeoutException as exc:
        raise ServiceUnavailableError(
            "The insight draft timed out. Try again."
        ) from exc
    except httpx.HTTPError as exc:
        logger.exception("Gemini request failed")
        raise ServiceUnavailableError(
            "The insight draft service is unavailable."
        ) from exc

    if response.status_code >= 400:
        logger.error(
            "Gemini returned %s: %s",
            response.status_code,
            response.text[:2000],
        )
        raise ServiceUnavailableError(
            "The insight draft service rejected the request."
        )

    try:
        parsed = json.loads(_extract_text(response.json()))
        return BriefNarrative.model_validate(parsed)
    except (ValueError, TypeError, KeyError) as exc:
        logger.exception("Could not parse Gemini brief JSON")
        raise ServiceUnavailableError(
            "The insight draft was not usable. Try again."
        ) from exc
