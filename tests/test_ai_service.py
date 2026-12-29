"""Unit tests for the AI provider client (no real network calls are made)."""

from __future__ import annotations

import json

import pytest
import requests

from backend.services import ai_service
from backend.services.ai_service import (
    PROVIDERS,
    AIService,
    AIServiceError,
    not_configured_message,
    public_ai_status,
    resolve_settings,
)

SECRET = "sk-unit-test-secret-value"


def make_config(**overrides) -> dict:
    config = {
        "AI_PROVIDER": "deepseek",
        "AI_API_KEY": SECRET,
        "AI_MODEL": "",
        "AI_BASE_URL": "",
        "AI_TIMEOUT": 5,
    }
    config.update(overrides)
    return config


class FakeHTTPResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("Response is not JSON")
        return self._payload


def completion(content=None, tool_calls=None, finish_reason="stop") -> dict:
    message: dict = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {
        "id": "chatcmpl-test",
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


@pytest.fixture()
def fake_post(monkeypatch):
    """Replace requests.post and capture what would have been sent."""
    captured: dict = {}

    def install(response=None, *, exc: Exception | None = None):
        def fake(url, headers=None, json=None, timeout=None):
            captured.update(url=url, headers=headers, json=json, timeout=timeout)
            if exc is not None:
                raise exc
            return response

        monkeypatch.setattr(ai_service.requests, "post", fake)
        return captured

    return install


# ---------------------------------------------------------------------------
# Configuration resolution
# ---------------------------------------------------------------------------


def test_deepseek_defaults():
    s = resolve_settings(make_config())
    assert s["configured"] is True
    assert s["provider"] == "deepseek"
    assert s["base_url"] == "https://api.deepseek.com/v1"
    assert s["model"] == "deepseek-chat"
    assert s["missing"] == []


@pytest.mark.parametrize("provider", ["openai", "openrouter", "groq", "gemini"])
def test_known_providers_are_configured_with_defaults(provider):
    s = resolve_settings(make_config(AI_PROVIDER=provider))
    assert s["configured"] is True
    assert s["base_url"] == PROVIDERS[provider]["base_url"]
    assert s["model"] == PROVIDERS[provider]["default_model"]
    assert s["base_url"].startswith("https://")
    assert not s["base_url"].endswith("/")


def test_model_override_and_base_url_override():
    s = resolve_settings(make_config(AI_MODEL="deepseek-reasoner", AI_BASE_URL="https://proxy.example.com/v1/"))
    assert s["model"] == "deepseek-reasoner"
    assert s["base_url"] == "https://proxy.example.com/v1"


def test_missing_key_is_reported_clearly():
    s = resolve_settings(make_config(AI_API_KEY=""))
    assert s["configured"] is False
    assert s["missing"] == ["AI_API_KEY"]
    message = not_configured_message(s)
    assert "AI_API_KEY" in message
    assert ".env" in message
    assert not_configured_message(resolve_settings(make_config(AI_API_KEY="   "))).startswith("AI provider is not configured")


def test_unknown_provider_is_reported():
    s = resolve_settings(make_config(AI_PROVIDER="mystery"))
    assert s["configured"] is False
    assert "Unsupported AI_PROVIDER 'mystery'" in s["issue"]
    assert "deepseek" in s["issue"]


def test_custom_provider_requires_base_url_and_model_but_not_key():
    s = resolve_settings(make_config(AI_PROVIDER="custom", AI_API_KEY=""))
    assert s["configured"] is False
    assert set(s["missing"]) == {"AI_BASE_URL", "AI_MODEL"}
    s = resolve_settings(
        make_config(AI_PROVIDER="custom", AI_API_KEY="", AI_BASE_URL="http://localhost:11434/v1", AI_MODEL="llama3.1")
    )
    assert s["configured"] is True
    assert s["requires_key"] is False


def test_invalid_timeout_falls_back_to_60():
    assert resolve_settings(make_config(AI_TIMEOUT="not-a-number"))["timeout"] == 60.0
    assert resolve_settings(make_config(AI_TIMEOUT=0))["timeout"] == 60.0


def test_public_ai_status_never_exposes_the_key():
    status = public_ai_status(make_config())
    dumped = json.dumps(status)
    assert SECRET not in dumped
    assert status["configured"] is True
    assert status["has_api_key"] is True
    assert "api_key" not in status
    assert {p["id"] for p in status["supported_providers"]} == set(PROVIDERS)


# ---------------------------------------------------------------------------
# Request building
# ---------------------------------------------------------------------------


def test_chat_without_key_raises_before_any_network_call(fake_post):
    captured = fake_post(FakeHTTPResponse(200, completion("hi")))
    service = AIService(make_config(AI_API_KEY=""))
    with pytest.raises(AIServiceError) as info:
        service.chat([{"role": "user", "content": "Hello"}])
    assert info.value.code == "ai_not_configured"
    assert info.value.status_code == 503
    assert "AI_API_KEY" in info.value.message
    assert captured == {}  # nothing was sent


def test_chat_builds_openai_compatible_request_and_parses_text(fake_post):
    captured = fake_post(FakeHTTPResponse(200, completion("  Hello there  ")))
    service = AIService(make_config())
    tools = [{"type": "function", "function": {"name": "create_lead", "parameters": {"type": "object"}}}]
    response = service.chat(
        [{"role": "user", "content": "Hi"}], tools=tools, temperature=0.3, max_tokens=123
    )
    assert captured["url"] == "https://api.deepseek.com/v1/chat/completions"
    assert captured["headers"]["Authorization"] == f"Bearer {SECRET}"
    assert captured["headers"]["Content-Type"] == "application/json"
    assert captured["timeout"] == 5.0
    assert captured["json"] == {
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": "Hi"}],
        "temperature": 0.3,
        "max_tokens": 123,
        "tools": tools,
        "tool_choice": "auto",
    }
    assert response.content == "Hello there"
    assert response.tool_calls == []
    assert response.finish_reason == "stop"


def test_chat_without_tools_omits_tools_fields(fake_post):
    captured = fake_post(FakeHTTPResponse(200, completion("ok")))
    AIService(make_config()).chat([{"role": "user", "content": "Hi"}])
    assert "tools" not in captured["json"]
    assert "tool_choice" not in captured["json"]


def test_chat_parses_tool_calls(fake_post):
    payload = completion(
        None,
        tool_calls=[
            {
                "id": "call_abc",
                "type": "function",
                "function": {"name": "create_lead", "arguments": '{"name": "Rahul"}'},
            },
            {
                "id": "call_def",
                "type": "function",
                "function": {"name": "list_leads", "arguments": {"status": "New"}},  # some providers send objects
            },
        ],
        finish_reason="tool_calls",
    )
    fake_post(FakeHTTPResponse(200, payload))
    response = AIService(make_config()).chat([{"role": "user", "content": "Hi"}], tools=[{"type": "function"}])
    assert response.content is None
    assert response.finish_reason == "tool_calls"
    assert [(tc.id, tc.name, tc.arguments) for tc in response.tool_calls] == [
        ("call_abc", "create_lead", '{"name": "Rahul"}'),
        ("call_def", "list_leads", '{"status": "New"}'),
    ]
    assert [tc.extra_content for tc in response.tool_calls] == [None, None]


def test_chat_preserves_provider_extra_content_on_tool_calls(fake_post):
    """Gemini 3.x returns a thought_signature with each tool call that must be echoed back."""
    extra = {"google": {"thought_signature": "sig-123"}}
    payload = completion(
        None,
        tool_calls=[
            {
                "id": "call_sig",
                "type": "function",
                "function": {"name": "get_dashboard_stats", "arguments": "{}"},
                "extra_content": extra,
            },
            {
                "id": "call_plain",
                "type": "function",
                "function": {"name": "list_leads", "arguments": "{}"},
            },
        ],
        finish_reason="tool_calls",
    )
    fake_post(FakeHTTPResponse(200, payload))
    response = AIService(make_config(AI_PROVIDER="gemini")).chat(
        [{"role": "user", "content": "Hi"}], tools=[{"type": "function"}]
    )
    assert response.tool_calls[0].extra_content == extra
    assert response.tool_calls[1].extra_content is None
    # The parsed copy is independent of the provider payload.
    extra["google"]["thought_signature"] = "mutated"
    assert response.tool_calls[0].extra_content["google"]["thought_signature"] == "sig-123"


def test_custom_provider_without_key_sends_no_authorization_header(fake_post):
    captured = fake_post(FakeHTTPResponse(200, completion("ok")))
    service = AIService(
        make_config(AI_PROVIDER="custom", AI_API_KEY="", AI_BASE_URL="http://localhost:11434/v1", AI_MODEL="llama3.1")
    )
    service.chat([{"role": "user", "content": "Hi"}])
    assert captured["url"] == "http://localhost:11434/v1/chat/completions"
    assert "Authorization" not in captured["headers"]
    assert captured["json"]["model"] == "llama3.1"


def test_content_list_is_joined_to_text(fake_post):
    payload = completion([{"type": "text", "text": "Hello "}, {"type": "text", "text": "world"}])
    fake_post(FakeHTTPResponse(200, payload))
    assert AIService(make_config()).chat([{"role": "user", "content": "Hi"}]).content == "Hello world"


def test_whitespace_only_content_becomes_none(fake_post):
    fake_post(FakeHTTPResponse(200, completion("   \n ")))
    assert AIService(make_config()).chat([{"role": "user", "content": "Hi"}]).content is None


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "status, code, expected_status, fragment",
    [
        (401, "ai_auth_error", 502, "rejected the API key"),
        (403, "ai_auth_error", 502, "rejected the API key"),
        (429, "ai_rate_limited", 429, "rate-limited"),
        (400, "ai_bad_request", 502, "rejected the request"),
        (404, "ai_bad_request", 502, "was not found"),
        (500, "ai_provider_error", 502, "returned an error"),
        (503, "ai_provider_error", 502, "returned an error"),
    ],
)
def test_http_errors_are_mapped_to_structured_ai_errors(fake_post, status, code, expected_status, fragment):
    fake_post(FakeHTTPResponse(status, {"error": {"message": "upstream failure detail"}}))
    with pytest.raises(AIServiceError) as info:
        AIService(make_config()).chat([{"role": "user", "content": "Hi"}])
    assert info.value.code == code
    assert info.value.status_code == expected_status
    assert fragment in info.value.message
    assert "upstream failure detail" in info.value.message


def test_google_style_list_error_payload_is_extracted(fake_post):
    """Google's OpenAI-compatible endpoint wraps errors in a single-item list."""
    payload = [
        {
            "error": {
                "code": 400,
                "message": "Function call is missing a thought_signature in functionCall parts.",
                "status": "INVALID_ARGUMENT",
            }
        }
    ]
    fake_post(FakeHTTPResponse(400, payload))
    with pytest.raises(AIServiceError) as info:
        AIService(make_config(AI_PROVIDER="gemini")).chat([{"role": "user", "content": "Hi"}])
    assert info.value.code == "ai_bad_request"
    assert info.value.status_code == 502
    assert "missing a thought_signature" in info.value.message


def test_auth_error_redacts_the_api_key_if_the_provider_echoes_it(fake_post):
    fake_post(FakeHTTPResponse(401, {"error": {"message": f"Invalid API key provided: {SECRET}"}}))
    with pytest.raises(AIServiceError) as info:
        AIService(make_config()).chat([{"role": "user", "content": "Hi"}])
    assert SECRET not in info.value.message
    assert "***" in info.value.message


def test_error_with_non_json_body_uses_text_snippet(fake_post):
    fake_post(FakeHTTPResponse(502, None, text="<html>Bad Gateway</html>"))
    with pytest.raises(AIServiceError) as info:
        AIService(make_config()).chat([{"role": "user", "content": "Hi"}])
    assert info.value.code == "ai_provider_error"
    assert "Bad Gateway" in info.value.message


def test_timeout_maps_to_ai_timeout(fake_post):
    fake_post(exc=requests.Timeout("read timed out"))
    with pytest.raises(AIServiceError) as info:
        AIService(make_config(AI_TIMEOUT=7)).chat([{"role": "user", "content": "Hi"}])
    assert info.value.code == "ai_timeout"
    assert info.value.status_code == 504
    assert "7s" in info.value.message


def test_connection_error_maps_to_ai_unreachable(fake_post):
    fake_post(exc=requests.ConnectionError("getaddrinfo failed"))
    with pytest.raises(AIServiceError) as info:
        AIService(make_config()).chat([{"role": "user", "content": "Hi"}])
    assert info.value.code == "ai_unreachable"
    assert info.value.status_code == 502


def test_non_json_success_body_is_ai_bad_response(fake_post):
    fake_post(FakeHTTPResponse(200, None, text="<html>proxy login</html>"))
    with pytest.raises(AIServiceError) as info:
        AIService(make_config()).chat([{"role": "user", "content": "Hi"}])
    assert info.value.code == "ai_bad_response"
    assert info.value.status_code == 502


@pytest.mark.parametrize("payload", [{"foo": "bar"}, {"choices": []}, {"choices": [{}]}, []])
def test_unexpected_response_shape_is_ai_bad_response(fake_post, payload):
    fake_post(FakeHTTPResponse(200, payload))
    with pytest.raises(AIServiceError) as info:
        AIService(make_config()).chat([{"role": "user", "content": "Hi"}])
    assert info.value.code == "ai_bad_response"


def test_test_connection(fake_post):
    fake_post(FakeHTTPResponse(200, completion("OK")))
    result = AIService(make_config()).test_connection()
    assert result["reply"] == "OK"
    assert result["provider"] == "deepseek"
    assert result["model"] == "deepseek-chat"
    assert result["latency_ms"] >= 0
