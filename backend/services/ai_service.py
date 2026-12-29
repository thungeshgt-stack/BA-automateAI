"""AI provider client for GT Automate AI.

The application talks to any OpenAI-compatible `/chat/completions` endpoint
that supports function (tool) calling. Provider defaults are declared in
PROVIDERS; everything is overridable through environment variables:

    AI_PROVIDER   deepseek | openai | openrouter | groq | gemini | custom
    AI_API_KEY    secret key (kept on the backend only, never sent to the browser)
    AI_MODEL      optional model override
    AI_BASE_URL   required only for provider=custom
    AI_TIMEOUT    request timeout in seconds (default 60)

No API key is required to *import* this module; methods raise AIServiceError
with code "ai_not_configured" when live AI is requested without credentials.
"""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field
from typing import Any

import requests

PROVIDERS: dict[str, dict[str, Any]] = {
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "requires_key": True,
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "requires_key": True,
    },
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "openai/gpt-4o-mini",
        "requires_key": True,
    },
    "groq": {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile",
        "requires_key": True,
    },
    "gemini": {
        "label": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-3.5-flash-lite",
        "requires_key": True,
    },
    "custom": {
        "label": "Custom (OpenAI-compatible)",
        "base_url": "",
        "default_model": "",
        "requires_key": False,  # locally hosted models may not need a key
    },
}


class AIServiceError(Exception):
    """A failure talking to the AI provider (or missing configuration)."""

    def __init__(self, code: str, message: str, status_code: int = 502):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message}


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: str  # raw JSON string as produced by the model
    # Provider-specific data returned alongside a tool call that must be echoed
    # back verbatim on the next request (e.g. Google Gemini's "thought_signature"
    # inside `extra_content`). None for providers that do not send any.
    extra_content: dict | None = None


@dataclass
class AIResponse:
    content: str | None
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    finish_reason: str | None = None
    usage: dict | None = None


def resolve_settings(config) -> dict:
    """Work out effective AI settings from Flask config / environment."""
    provider = str(config.get("AI_PROVIDER") or "").strip().lower()
    api_key = str(config.get("AI_API_KEY") or "").strip()
    timeout_raw = config.get("AI_TIMEOUT", 60)
    try:
        timeout = float(timeout_raw)
        if timeout <= 0:
            timeout = 60.0
    except (TypeError, ValueError):
        timeout = 60.0

    spec = PROVIDERS.get(provider)
    missing: list[str] = []
    issue: str | None = None

    if spec is None:
        issue = f"Unsupported AI_PROVIDER '{provider or '(empty)'}'. Use one of: {', '.join(PROVIDERS)}."
        base_url, model, label, requires_key = "", "", provider or "unknown", False
    else:
        label = spec["label"]
        requires_key = spec["requires_key"]
        base_url = str(config.get("AI_BASE_URL") or spec["base_url"]).strip().rstrip("/")
        model = str(config.get("AI_MODEL") or spec["default_model"]).strip()
        if requires_key and not api_key:
            missing.append("AI_API_KEY")
        if provider == "custom":
            if not base_url:
                missing.append("AI_BASE_URL")
            if not model:
                missing.append("AI_MODEL")
        elif not base_url:
            missing.append("AI_BASE_URL")

    configured = issue is None and not missing
    return {
        "provider": provider,
        "label": label,
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "timeout": timeout,
        "requires_key": requires_key,
        "configured": configured,
        "missing": missing,
        "issue": issue,
    }


def not_configured_message(settings: dict) -> str:
    if settings.get("issue"):
        base = settings["issue"]
    else:
        base = f"AI provider is not configured: missing {', '.join(settings['missing'])}."
    return (
        f"{base} Add the value(s) to your .env file (see .env.example), "
        "then restart the server. CRM, tasks, email analysis and document "
        "extraction keep working without AI."
    )


def public_ai_status(config) -> dict:
    """Safe-to-expose AI status for the Settings page (never includes the key)."""
    s = resolve_settings(config)
    hint = ""
    if s["configured"]:
        hint = "AI features are enabled."
    elif s["issue"]:
        hint = s["issue"]
    else:
        hint = f"Missing: {', '.join(s['missing'])}. Add to .env and restart the server."
    return {
        "configured": s["configured"],
        "provider": s["provider"],
        "provider_label": s["label"],
        "model": s["model"],
        "base_url": s["base_url"],
        "requires_key": s["requires_key"],
        "has_api_key": bool(s["api_key"]),
        "missing": s["missing"],
        "issue": s["issue"],
        "supported_providers": [
            {"id": pid, "label": p["label"], "default_model": p["default_model"]} for pid, p in PROVIDERS.items()
        ],
        "message": hint,
    }


def _redact(text: str, secret: str) -> str:
    if secret and secret in text:
        text = text.replace(secret, "***")
    return text


def _provider_error_text(resp) -> str:
    """Best-effort extraction of a short provider error message."""
    try:
        payload = resp.json()
    except ValueError:
        return (resp.text or "").strip()[:300]
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or err.get("code") or "")[:300]
        if isinstance(err, str):
            return err[:300]
        if payload.get("message"):
            return str(payload["message"])[:300]
        return ""
    if isinstance(payload, list) and payload:
        # Google's OpenAI-compatible endpoint wraps errors in a single-item list:
        # [{"error": {"code": 400, "message": "...", "status": "INVALID_ARGUMENT"}}]
        first = payload[0]
        if isinstance(first, dict):
            err = first.get("error")
            if isinstance(err, dict):
                return str(err.get("message") or err.get("code") or "")[:300]
            if isinstance(err, str):
                return err[:300]
            if first.get("message"):
                return str(first["message"])[:300]
    return ""


class AIService:
    """Thin client around an OpenAI-compatible chat completions endpoint."""

    def __init__(self, config):
        self.settings = resolve_settings(config)

    # -- configuration helpers ------------------------------------------------
    @property
    def configured(self) -> bool:
        return bool(self.settings["configured"])

    def require_configured(self) -> None:
        if not self.configured:
            raise AIServiceError("ai_not_configured", not_configured_message(self.settings), 503)

    # -- core call ------------------------------------------------------------
    def chat(
        self,
        messages: list[dict],
        *,
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1500,
    ) -> AIResponse:
        """Call the provider's chat completions endpoint once.

        Returns the assistant message (text and/or requested tool calls).
        Raises AIServiceError for configuration, network, HTTP and parsing errors.
        """
        self.require_configured()
        s = self.settings

        payload: dict[str, Any] = {
            "model": s["model"],
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice or "auto"

        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if s["api_key"]:
            headers["Authorization"] = f"Bearer {s['api_key']}"

        url = f"{s['base_url']}/chat/completions"
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=s["timeout"])
        except requests.Timeout as exc:
            raise AIServiceError(
                "ai_timeout",
                f"The AI provider ({s['label']}) did not respond within {s['timeout']:.0f}s. Try again.",
                504,
            ) from exc
        except requests.RequestException as exc:
            raise AIServiceError(
                "ai_unreachable",
                f"Could not reach the AI provider ({s['label']}). Check your internet connection "
                "and AI_BASE_URL / AI_PROVIDER, then try again.",
                502,
            ) from exc

        if resp.status_code >= 400:
            self._raise_for_status(resp)

        try:
            data = resp.json()
        except ValueError as exc:
            raise AIServiceError(
                "ai_bad_response", "The AI provider returned a response that was not valid JSON.", 502
            ) from exc

        return self._parse_response(data)

    def _raise_for_status(self, resp) -> None:
        s = self.settings
        detail = _redact(_provider_error_text(resp), s["api_key"])
        suffix = f" Provider said: {detail}" if detail else ""
        status = resp.status_code
        if status in (401, 403):
            raise AIServiceError(
                "ai_auth_error",
                f"The AI provider ({s['label']}) rejected the API key (HTTP {status}). "
                f"Check AI_API_KEY in your .env file.{suffix}",
                502,
            )
        if status == 429:
            raise AIServiceError(
                "ai_rate_limited",
                f"The AI provider rate-limited the request (HTTP 429). Wait a moment and try again.{suffix}",
                429,
            )
        if status == 404:
            raise AIServiceError(
                "ai_bad_request",
                f"Model '{s['model']}' or endpoint was not found at the AI provider (HTTP 404). "
                f"Check AI_MODEL / AI_BASE_URL.{suffix}",
                502,
            )
        if 400 <= status < 500:
            raise AIServiceError(
                "ai_bad_request",
                f"The AI provider rejected the request (HTTP {status}).{suffix}",
                502,
            )
        raise AIServiceError(
            "ai_provider_error",
            f"The AI provider ({s['label']}) returned an error (HTTP {status}).{suffix}",
            502,
        )

    @staticmethod
    def _parse_response(data) -> AIResponse:
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AIServiceError(
                "ai_bad_response",
                "The AI provider returned an unexpected response shape (no choices/message).",
                502,
            ) from exc

        content = message.get("content")
        if isinstance(content, list):
            # Some providers return content as a list of typed parts.
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        if content is not None and not isinstance(content, str):
            content = str(content)

        tool_calls: list[ToolCallRequest] = []
        for index, raw in enumerate(message.get("tool_calls") or []):
            function = (raw or {}).get("function") or {}
            name = function.get("name")
            if not name:
                continue
            arguments = function.get("arguments")
            if arguments is None:
                arguments = "{}"
            elif not isinstance(arguments, str):
                import json

                arguments = json.dumps(arguments)
            raw_extra = raw.get("extra_content")
            extra_content = copy.deepcopy(raw_extra) if isinstance(raw_extra, dict) and raw_extra else None
            tool_calls.append(
                ToolCallRequest(
                    id=str(raw.get("id") or f"call_{index}"),
                    name=str(name),
                    arguments=arguments,
                    extra_content=extra_content,
                )
            )

        return AIResponse(
            content=content.strip() if isinstance(content, str) and content.strip() else None,
            tool_calls=tool_calls,
            finish_reason=choice.get("finish_reason"),
            usage=data.get("usage") if isinstance(data, dict) else None,
        )

    # -- diagnostics ----------------------------------------------------------
    def test_connection(self) -> dict:
        """Cheap live call used by the Settings page 'Test connection' button."""
        self.require_configured()
        started = time.perf_counter()
        response = self.chat(
            [
                {"role": "system", "content": "You are a connectivity check. Reply with exactly: OK"},
                {"role": "user", "content": "Reply with OK."},
            ],
            temperature=0.0,
            max_tokens=16,
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
        return {
            "reply": (response.content or "")[:120],
            "model": self.settings["model"],
            "provider": self.settings["provider"],
            "latency_ms": latency_ms,
        }
