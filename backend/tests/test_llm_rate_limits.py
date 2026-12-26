import asyncio
from types import SimpleNamespace

import httpx
import pytest

from twiggy_genie.agent import llm_client


@pytest.mark.parametrize(
    "value,expected",
    [
        ("2", 2.0),
        ("7.66s", 7.66),
        ("1m2s", 62.0),
        ("250ms", 0.25),
        (None, None),
        ("invalid", None),
    ],
)
def test_parse_provider_reset_duration(value, expected):
    assert llm_client._parse_duration_seconds(value) == expected


def test_llm_rate_limit_error_preserves_provider_headers(monkeypatch):
    monkeypatch.setattr(
        llm_client,
        "settings",
        SimpleNamespace(
            llm_base_url="https://llm.example/v1",
            llm_api_key="test-key",
            llm_model="test-model",
            llm_timeout_seconds=10.0,
        ),
    )

    def handler(request):
        return httpx.Response(
            429,
            headers={
                "retry-after": "3",
                "x-ratelimit-reset-tokens": "8.5s",
                "x-ratelimit-reset-requests": "42s",
            },
            json={
                "error": {
                    "message": "Rate limit reached"
                }
            },
        )

    with pytest.raises(llm_client.LLMRateLimitError) as captured:
        asyncio.run(
            llm_client.chat_completion(
                messages=[
                    {"role": "user", "content": "Find restaurants"}
                ],
                tools=[],
                transport=httpx.MockTransport(handler),
            )
        )

    error = captured.value

    assert error.retry_after_seconds == 3.0
    assert error.reset_tokens_seconds == 8.5
    assert error.reset_requests_seconds == 42.0
