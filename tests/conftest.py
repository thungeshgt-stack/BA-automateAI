"""Pytest fixtures.

Every test gets its own throw-away SQLite database and uploads folder in
tmp_path, so tests never touch the real application data.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.ai_service import AIService  # noqa: E402
from tests.helpers import FAKE_API_KEY, ScriptedAI, make_test_app  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    """Application WITHOUT an AI API key (the user's current situation)."""
    return make_test_app(tmp_path, api_key="")


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def ai_app(tmp_path):
    """Application WITH an AI key configured. Tests must fake the network call."""
    return make_test_app(tmp_path, api_key=FAKE_API_KEY)


@pytest.fixture()
def ai_client(ai_app):
    return ai_app.test_client()


@pytest.fixture()
def fake_ai(monkeypatch):
    """Install a scripted fake LLM: fake_ai([response_or_exception, ...])."""

    def install(script: list) -> ScriptedAI:
        scripted = ScriptedAI(script)
        monkeypatch.setattr(AIService, "chat", scripted)
        return scripted

    return install
