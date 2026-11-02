"""Groq chat completions with tool calling, for the data agent."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from app.core.config import settings
from app.core.exceptions import ServiceUnavailableError

logger = logging.getLogger(__name__)

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_TIMEOUT_S = 60.0
RETRYABLE_STATUSES = {429, 500, 502, 503}
MAX_ATTEMPTS = 3
# Groq rejects a turn with these codes when gpt-oss writes text where a tool
# call was expected (or text it can't parse). The same request usually
# succeeds on a second try. A turn that requires a tool falls back to "auto"
# on its last try, so the model can at least answer in text.
RETRY_CODES = {"output_parse_failed", "tool_use_failed"}
TOOL_CHOICES = ("auto", "auto")


def _model() -> str:
    return settings.GROQ_MODEL.strip() or "openai/gpt-oss-120b"


def _error_code(response: httpx.Response) -> str | None:
    try:
        error = response.json().get("error") or {}
    except ValueError:
        return None
    return error.get("code") if isinstance(error, dict) else None


async def _post(http: httpx.AsyncClient, headers: dict[str, str], body: dict[str, Any]) -> httpx.Response:
    """One request, retried on timeouts and transient statuses."""
    response: httpx.Response | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = await http.post(GROQ_CHAT_URL, headers=headers, json=body)
        except httpx.TimeoutException as exc:
            if attempt == MAX_ATTEMPTS:
                raise ServiceUnavailableError("The data agent timed out. Try again.") from exc
            await asyncio.sleep(2 ** (attempt - 1))
            continue
        if response.status_code in RETRYABLE_STATUSES and attempt < MAX_ATTEMPTS:
            logger.warning(
                "Groq returned %s (attempt %s/%s): %s",
                response.status_code,
                attempt,
                MAX_ATTEMPTS,
                response.text[:500],
            )
            await asyncio.sleep(2 ** (attempt - 1))
            continue
        return response
    assert response is not None
    return response


async def complete(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    *,
    require: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """One model turn. Returns the assistant message (content and/or tool_calls).

    `require` names the one tool the model must call this turn (the agent uses
    it to force `reply` when it is out of turns).
    """
    api_key = settings.GROQ_API_KEY.strip() or settings.LLM_API_KEY.strip()
    if not api_key:
        raise ServiceUnavailableError("The data agent is not configured. Set GROQ_API_KEY.")
    headers = {"authorization": f"Bearer {api_key}", "content-type": "application/json"}
    choices: tuple[Any, ...] = TOOL_CHOICES
    if require:
        named = {"type": "function", "function": {"name": require}}
        choices = (named, named, "auto")

    async def turn(http: httpx.AsyncClient) -> httpx.Response:
        response: httpx.Response | None = None
        for attempt, tool_choice in enumerate(choices, start=1):
            body = {
                "model": _model(),
                "messages": messages,
                "tools": tools,
                "tool_choice": tool_choice,
                "temperature": 0.2,
            }
            response = await _post(http, headers, body)
            code = _error_code(response) if response.status_code == 400 else None
            if code in RETRY_CODES:
                logger.warning(
                    "Groq rejected the model's output: %s (attempt %s/%s, tool_choice=%s)",
                    code,
                    attempt,
                    len(choices),
                    tool_choice,
                )
                continue
            return response
        assert response is not None
        return response

    try:
        if client is None:
            async with httpx.AsyncClient(timeout=GROQ_TIMEOUT_S) as own:
                response = await turn(own)
        else:
            response = await turn(client)
    except httpx.HTTPError as exc:
        logger.exception("Groq request failed")
        raise ServiceUnavailableError("The data agent is unavailable.") from exc

    if response.status_code >= 400:
        logger.error("Groq returned %s: %s", response.status_code, response.text[:2000])
        if response.status_code in RETRYABLE_STATUSES:
            raise ServiceUnavailableError("The data agent is busy. Try again in a moment.")
        raise ServiceUnavailableError("The data agent could not answer that. Try rephrasing.")

    try:
        message = response.json()["choices"][0]["message"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ServiceUnavailableError("The data agent's answer was not usable.") from exc
    if not isinstance(message, dict):
        raise ServiceUnavailableError("The data agent's answer was not usable.")
    return message
