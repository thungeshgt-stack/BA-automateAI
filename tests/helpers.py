"""Shared test helpers: API seeding functions and a scripted fake LLM."""

from __future__ import annotations

import json
from pathlib import Path

from backend.app import create_app
from backend.services.ai_service import AIResponse, ToolCallRequest

FAKE_API_KEY = "test-key-not-a-real-credential"


def make_test_app(tmp_path: Path, *, api_key: str = ""):
    """Build a Flask app backed by a temporary SQLite file and uploads folder."""
    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
            "UPLOAD_FOLDER": str(tmp_path / "uploads"),
            "AI_PROVIDER": "deepseek",
            "AI_API_KEY": api_key,
            "AI_MODEL": "",
            "AI_BASE_URL": "",
            "AI_TIMEOUT": 5,
        }
    )


# ---------------------------------------------------------------------------
# Seeding helpers (always go through the real REST API)
# ---------------------------------------------------------------------------


def create_lead(client, **overrides) -> dict:
    payload = {
        "name": "Rahul Sharma",
        "email": "rahul@abcconstructions.example",
        "company": "ABC Constructions",
        "requirements": "Needs a new website",
        "status": "New",
    }
    payload.update(overrides)
    response = client.post("/api/leads", json=payload)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["data"]["lead"]


def create_task(client, **overrides) -> dict:
    payload = {"title": "Follow up with Rahul", "priority": "Medium", "status": "Pending"}
    payload.update(overrides)
    response = client.post("/api/tasks", json=payload)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["data"]["task"]


def create_draft(client, **overrides) -> dict:
    payload = {
        "subject": "Re: Website quotation",
        "original_email": "Please send a quotation for a new website.",
        "body": "Dear Customer,\n\nThank you for your enquiry. We will share the quotation shortly.\n\nRegards,\nTeam",
        "tone": "Professional",
        "source": "manual",
    }
    payload.update(overrides)
    response = client.post("/api/emails", json=payload)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["data"]["draft"]


# ---------------------------------------------------------------------------
# Fake LLM plumbing
# ---------------------------------------------------------------------------


def tool_response(name: str, arguments: dict | str | None = None, *, call_id: str = "call_1", content: str | None = None) -> AIResponse:
    """An AIResponse in which the model requests one tool call."""
    if isinstance(arguments, str):
        raw = arguments  # lets tests send malformed JSON on purpose
    else:
        raw = json.dumps(arguments or {})
    return AIResponse(
        content=content,
        tool_calls=[ToolCallRequest(id=call_id, name=name, arguments=raw)],
    )


def multi_tool_response(calls: list[tuple[str, dict]], *, content: str | None = None) -> AIResponse:
    """An AIResponse requesting several tool calls in a single assistant turn."""
    return AIResponse(
        content=content,
        tool_calls=[
            ToolCallRequest(id=f"call_{index + 1}", name=name, arguments=json.dumps(args))
            for index, (name, args) in enumerate(calls)
        ],
    )


def text_response(content: str) -> AIResponse:
    return AIResponse(content=content, tool_calls=[])


class ScriptedAI:
    """Drop-in replacement for AIService.chat that replays a fixed script.

    Each script item is either an AIResponse or an exception to raise.
    Every call's messages/tools are recorded in `self.calls` for assertions.
    """

    def __init__(self, script: list):
        self.script = list(script)
        self.calls: list[dict] = []

    def __call__(self, messages, *, tools=None, tool_choice=None, temperature=0.2, max_tokens=1500):
        # Installed with monkeypatch.setattr(AIService, "chat", scripted): as a plain
        # function on the class it receives the call arguments directly (not self).
        self.calls.append(
            {
                "messages": [dict(message) for message in messages],
                "tools": tools,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )
        if not self.script:
            raise AssertionError("ScriptedAI ran out of scripted responses (unexpected extra LLM call).")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
