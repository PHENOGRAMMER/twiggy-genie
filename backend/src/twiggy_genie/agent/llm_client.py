from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from twiggy_genie.core.config import settings


# Gemini 3.5 Flash-Lite has a 15 RPM limit in the current project.
# Five seconds between request starts caps this process at 12 RPM.
_GEMINI_MIN_REQUEST_INTERVAL_SECONDS = 5.0
_gemini_request_lock = asyncio.Lock()
_last_gemini_request_at = 0.0


async def _wait_for_gemini_request_slot() -> None:
    """Space Gemini API request starts to remain below the RPM limit."""
    global _last_gemini_request_at

    async with _gemini_request_lock:
        now = time.monotonic()
        elapsed = now - _last_gemini_request_at
        delay = _GEMINI_MIN_REQUEST_INTERVAL_SECONDS - elapsed

        if delay > 0:
            await asyncio.sleep(delay)

        _last_gemini_request_at = time.monotonic()



class LLMNotConfigured(RuntimeError):
    """Raised when no compatible model endpoint is configured."""


class LLMProviderError(RuntimeError):
    """Raised when the configured model endpoint cannot serve a request."""


class LLMRateLimitError(LLMProviderError):
    """Raised when the provider rejects a request due to rate limits."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: float | None = None,
        reset_tokens_seconds: float | None = None,
        reset_requests_seconds: float | None = None,
    ):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
        self.reset_tokens_seconds = reset_tokens_seconds
        self.reset_requests_seconds = reset_requests_seconds


def _parse_duration_seconds(value: str | None) -> float | None:
    """Parse Retry-After seconds or durations such as 7.66s and 1m2s."""

    if not value:
        return None

    value = value.strip()

    try:
        numeric = float(value)
        return max(0.0, numeric)
    except ValueError:
        pass

    try:
        parsed_date = parsedate_to_datetime(value)

        if parsed_date.tzinfo is None:
            parsed_date = parsed_date.replace(tzinfo=timezone.utc)

        return max(
            0.0,
            (parsed_date - datetime.now(timezone.utc)).total_seconds(),
        )
    except (TypeError, ValueError, OverflowError):
        pass

    matches = re.findall(
        r"(\d+(?:\.\d+)?)(ms|s|m|h)",
        value,
        flags=re.IGNORECASE,
    )

    if not matches:
        return None

    multipliers = {
        "ms": 0.001,
        "s": 1.0,
        "m": 60.0,
        "h": 3600.0,
    }

    return sum(
        float(number) * multipliers[unit.lower()]
        for number, unit in matches
    )


async def chat_completion(
    *,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """
    Call an OpenAI-compatible chat-completions endpoint.

    Local providers may omit LLM_API_KEY.
    LLM_BASE_URL should normally end in /v1.
    """

    base_url = settings.llm_base_url
    model = settings.llm_model

    if not base_url or not model:
        raise LLMNotConfigured(
            "The AI agent is not configured. "
            "Set LLM_BASE_URL and LLM_MODEL."
        )

    base_url = base_url.rstrip("/")

    endpoint = (
        base_url
        if base_url.endswith("/chat/completions")
        else f"{base_url}/chat/completions"
    )

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    if settings.llm_api_key:
        headers["Authorization"] = (
            f"Bearer {settings.llm_api_key}"
        )

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
    }

    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    # Gemini Helium uses Gemini-specific thinking_config.
    # reasoning_effort="minimal" is not a supported value.
    if (
        "generativelanguage.googleapis.com" in base_url
        and model == "gemini-helium"
    ):
        payload["extra_body"] = {
            "google": {
                "thinking_config": {
                    "thinking_level": "MINIMAL"
                }
            }
        }

    timeout = httpx.Timeout(settings.llm_timeout_seconds)

    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            transport=transport,
        ) as client:
            for attempt in range(3):
                try:
                    if (
                        "generativelanguage.googleapis.com" in base_url
                        and transport is None
                    ):
                        await _wait_for_gemini_request_slot()

                    response = await client.post(
                        endpoint,
                        headers=headers,
                        json=payload,
                    )
                    response.raise_for_status()
                    break
                except httpx.HTTPStatusError as exc:
                    if (
                        exc.response.status_code not in {500, 502, 503, 504}
                        or attempt == 2
                    ):
                        raise
                    await asyncio.sleep(1 + attempt)

    except httpx.TimeoutException as exc:
        raise LLMProviderError(
            "The AI provider request timed out."
        ) from exc

    except httpx.HTTPStatusError as exc:
        provider_response = exc.response

        if provider_response.status_code == 429:
            response_headers = provider_response.headers

            retry_after = _parse_duration_seconds(
                response_headers.get("retry-after")
            )

            reset_tokens = _parse_duration_seconds(
                response_headers.get("x-ratelimit-reset-tokens")
            )

            reset_requests = _parse_duration_seconds(
                response_headers.get("x-ratelimit-reset-requests")
            )

            raise LLMRateLimitError(
                "The AI provider rate limit was reached.",
                retry_after_seconds=retry_after,
                reset_tokens_seconds=reset_tokens,
                reset_requests_seconds=reset_requests,
            ) from exc

        raise LLMProviderError(
            f"The AI provider returned HTTP "
            f"{provider_response.status_code}."
        ) from exc

    except httpx.HTTPError as exc:
        raise LLMProviderError(
            "The AI provider could not be reached."
        ) from exc

    try:
        data = response.json()
        choices = data["choices"]
        message = choices[0]["message"]

    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise LLMProviderError(
            "The AI provider returned an invalid chat-completions response."
        ) from exc

    if not isinstance(message, dict):
        raise LLMProviderError(
            "The AI provider returned an invalid assistant message."
        )

    return message
