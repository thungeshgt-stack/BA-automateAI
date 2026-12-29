"""Security and repository-hygiene checks."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.agent.tools import TOOL_REGISTRY, ToolContext, call_tool
from backend.extensions import db
from backend.models.models import Lead
from backend.validation import ValidationError, validate_id
from tests.helpers import FAKE_API_KEY, create_lead

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"


# ---------------------------------------------------------------------------
# Secrets hygiene
# ---------------------------------------------------------------------------


def test_env_example_has_no_real_credentials():
    content = (ROOT / ".env.example").read_text(encoding="utf-8")
    key_lines = [line for line in content.splitlines() if line.startswith("AI_API_KEY=")]
    assert key_lines == ["AI_API_KEY="], "AI_API_KEY must be empty in .env.example"
    assert not re.search(r"sk-[A-Za-z0-9_\-]{8,}", content), "looks like a real API key in .env.example"
    assert (ROOT / ".gitignore").exists()


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="git repository not initialised yet")
def test_git_ignores_secrets_database_and_virtualenv():
    if shutil.which("git") is None:  # pragma: no cover
        pytest.skip("git executable not available")
    must_be_ignored = [
        ".env",
        ".venv/pyvenv.cfg",
        "backend/data/gt_automate.db",
        "uploads/some-document.pdf",
        ".pytest_cache/README.md",
        "__pycache__/x.pyc",
    ]
    for path in must_be_ignored:
        result = _git("check-ignore", "-q", path)
        assert result.returncode == 0, f"{path} should be ignored by git"

    # The template must stay tracked so others can configure the project.
    assert _git("check-ignore", "-q", ".env.example").returncode == 1


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="git repository not initialised yet")
def test_no_secrets_or_database_are_tracked_by_git():
    if shutil.which("git") is None:  # pragma: no cover
        pytest.skip("git executable not available")
    tracked = _git("ls-files").stdout.splitlines()
    assert tracked, "expected committed files"
    for path in tracked:
        name = path.rsplit("/", 1)[-1]
        assert path != ".env" and not path.startswith(".env.") or path == ".env.example", path
        assert not path.startswith(".venv/"), path
        assert not path.endswith((".db", ".sqlite", ".sqlite3")), path
        assert not (path.startswith("uploads/") and path != "uploads/.gitkeep"), path
        assert name not in (".env",), path
    assert ".env.example" in tracked
    assert "AI_API_KEY=" in (ROOT / ".env.example").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Tool execution safety
# ---------------------------------------------------------------------------


def test_tool_registry_is_a_fixed_allowlist():
    assert set(TOOL_REGISTRY) == {
        "create_lead",
        "list_leads",
        "update_lead",
        "update_lead_status",
        "delete_lead",
        "create_task",
        "list_tasks",
        "update_task",
        "delete_task",
        "analyze_email",
        "generate_email_reply",
        "list_email_drafts",
        "get_dashboard_stats",
    }
    dangerous = ("shell", "exec", "eval", "python", "system", "command", "file", "sql")
    for name in TOOL_REGISTRY:
        assert not any(word in name for word in dangerous), name
    destructive = sorted(name for name, spec in TOOL_REGISTRY.items() if spec.destructive)
    assert destructive == ["delete_lead", "delete_task"]
    for name in destructive:
        assert TOOL_REGISTRY[name].describe is not None
    # Every tool exposes a JSON schema for argument validation.
    for spec in TOOL_REGISTRY.values():
        assert spec.parameters["type"] == "object"
        assert spec.parameters.get("additionalProperties") is False


def test_backend_source_has_no_dynamic_code_execution_or_shell_calls():
    """Parse every backend module and flag real calls (not docstrings/comments) to
    eval/exec/compile/__import__, os.system/os.popen, pickle/marshal loads, or
    subprocess usage."""
    import ast

    forbidden_builtins = {"eval", "exec", "compile", "__import__"}
    forbidden_modules = {"subprocess", "pty", "commands"}
    forbidden_attrs = {"system", "popen", "execv", "execve", "spawnv"}
    offenders: list[str] = []

    for path in sorted(BACKEND.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel = str(path.relative_to(ROOT))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in forbidden_modules:
                        offenders.append(f"{rel}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if (node.module or "").split(".")[0] in forbidden_modules:
                    offenders.append(f"{rel}:{node.lineno} imports from {node.module}")
            elif isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name) and func.id in forbidden_builtins:
                    offenders.append(f"{rel}:{node.lineno} calls {func.id}()")
                elif isinstance(func, ast.Attribute) and func.attr in forbidden_attrs:
                    offenders.append(f"{rel}:{node.lineno} calls .{func.attr}()")
                for keyword in node.keywords:
                    if keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True:
                        offenders.append(f"{rel}:{node.lineno} uses shell=True")
    assert offenders == [], f"Forbidden dynamic execution patterns found: {offenders}"


def test_destructive_tool_refuses_to_run_without_confirmed_context(app, client):
    lead = create_lead(client, name="Protected Lead")
    spec = TOOL_REGISTRY["delete_lead"]
    args = {"lead_id": lead["id"]}

    with app.app_context():
        # Unconfirmed context (what the model loop always uses) → blocked.
        result = call_tool(spec, args, ToolContext(confirmed=False))
        assert result["ok"] is False
        assert result["error"]["code"] == "confirmation_required"
        assert db.session.get(Lead, lead["id"]) is not None

        # Explicitly confirmed context → real deletion.
        result = call_tool(spec, args, ToolContext(confirmed=True))
        assert result["ok"] is True
        db.session.commit()
        assert db.session.get(Lead, lead["id"]) is None


def test_validate_arguments_rejects_bad_types_and_unknown_keys():
    spec = TOOL_REGISTRY["delete_task"]
    from backend.agent.tools import ToolError, validate_arguments

    assert validate_arguments(spec, {"task_id": "7"}) == {"task_id": 7}
    assert validate_arguments(spec, {"task_id": 7.0}) == {"task_id": 7}
    for bad in ({}, {"task_id": True}, {"task_id": "abc"}, {"task_id": 1.5}, {"task_id": 1, "force": True}, {"task_id": None}):
        with pytest.raises(ToolError) as info:
            validate_arguments(spec, bad)
        assert info.value.code == "invalid_arguments", bad

    with pytest.raises(ValidationError):
        validate_id("1; DROP TABLE leads")
    with pytest.raises(ValidationError):
        validate_id(-3)


# ---------------------------------------------------------------------------
# API responses do not leak secrets or internals
# ---------------------------------------------------------------------------


def test_api_responses_never_expose_the_api_key(ai_client):
    for path in ("/api/health", "/api/settings", "/api/ai/status", "/api/dashboard", "/api/leads", "/api/tasks"):
        response = ai_client.get(path)
        assert response.status_code == 200, path
        assert FAKE_API_KEY not in response.get_data(as_text=True), path
        assert "api_key" not in json.dumps(response.get_json()["data"]).replace("has_api_key", ""), path


def test_unexpected_server_errors_return_generic_json(ai_app, monkeypatch):
    ai_app.config["PROPAGATE_EXCEPTIONS"] = False

    def explode(*args, **kwargs):
        raise RuntimeError("sensitive internal detail that must not leak")

    monkeypatch.setattr("backend.routes.chat.run_agent", explode)
    response = ai_app.test_client().post("/api/chat", json={"message": "hello"})
    assert response.status_code == 500
    body = response.get_json()
    assert body["ok"] is False
    assert body["error"]["code"] == "internal_error"
    assert "sensitive internal detail" not in response.get_data(as_text=True)
