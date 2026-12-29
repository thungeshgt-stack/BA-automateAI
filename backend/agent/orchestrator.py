"""Agent orchestrator: the loop that turns a natural-language instruction into
validated tool executions and a truthful final answer.

Flow
----
1. Persist the user message in a conversation and open an "instruction" activity.
2. Send the conversation + tool schemas to the configured LLM.
3. For each tool call requested by the model:
      a. look the name up in TOOL_REGISTRY (unknown tools are rejected),
      b. parse and validate the JSON arguments against the tool schema,
      c. destructive tools → create a PendingAction (NOT executed) and tell the
         model that confirmation is required,
      d. otherwise execute the handler, commit, and record a tool activity.
4. Feed tool results back to the model until it returns a final answer.
5. Save the assistant message with metadata about tool executions and return it.

The user-facing confirmation endpoint (`resolve_pending_action`) is the only
code path allowed to execute destructive tools.
"""

from __future__ import annotations

import json
import time

from flask import current_app

from ..extensions import db
from ..models.models import (
    AgentActivity,
    Conversation,
    Message,
    PendingAction,
    iso_utc,
    utcnow,
)
from ..services.ai_service import AIService, AIServiceError
from ..validation import ValidationError, clean_text, validate_id
from .prompts import build_system_prompt
from .tools import (
    TOOL_REGISTRY,
    ToolContext,
    ToolError,
    describe_tool_call,
    error_result,
    openai_tool_schemas,
    parse_tool_arguments,
    timed_call_tool,
    validate_arguments,
)

MAX_TOOL_ROUNDS = 6
HISTORY_LIMIT = 12
MAX_TOOL_CONTENT_CHARS = 16000


class AgentError(Exception):
    """An error that should be returned to the client as a structured JSON error."""

    def __init__(self, code: str, message: str, status_code: int = 500, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}

    def to_dict(self) -> dict:
        data = {"code": self.code, "message": self.message}
        if self.details:
            data["details"] = self.details
        return data


# ---------------------------------------------------------------------------
# Small persistence helpers
# ---------------------------------------------------------------------------


def _safe_commit() -> str | None:
    """Commit the session; on failure roll back, log the traceback and return an error message."""
    try:
        db.session.commit()
        return None
    except Exception:  # noqa: BLE001 - converted into a structured error after logging
        db.session.rollback()
        current_app.logger.exception("Database commit failed")
        return "The database could not save the change. Nothing was modified."


def _excerpt(text: str | None, limit: int = 500) -> str:
    value = (text or "").strip().replace("\r\n", "\n")
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _make_title(text: str) -> str:
    collapsed = " ".join(text.split())
    return collapsed if len(collapsed) <= 60 else collapsed[:59] + "…"


def _record_tool_activity(
    conversation_id: int,
    tool_name: str,
    arguments: dict | None,
    *,
    status: str,
    summary: str | None,
    error: str | None,
    duration_ms: int,
) -> None:
    db.session.add(
        AgentActivity(
            conversation_id=conversation_id,
            kind="tool",
            tool_name=tool_name,
            arguments=arguments,
            result_summary=_excerpt(summary, 600) if summary else None,
            status=status,
            error_message=_excerpt(error, 1000) if error else None,
            duration_ms=duration_ms,
        )
    )
    commit_error = _safe_commit()
    if commit_error:
        current_app.logger.error("Tool activity for '%s' could not be recorded: %s", tool_name, commit_error)


def _mark_instruction_error(activity_id: int, message: str, started: float) -> None:
    db.session.rollback()
    activity = db.session.get(AgentActivity, activity_id)
    if activity is None:
        return
    activity.status = "error"
    activity.error_message = _excerpt(message, 1000)
    activity.duration_ms = int((time.perf_counter() - started) * 1000)
    _safe_commit()


def _fallback_summary(executions: list[dict]) -> str:
    """Factual summary built from tool results, used if the model returns no text."""
    lines = []
    for entry in executions:
        if entry["status"] == "success":
            lines.append(f"- {entry['summary']}")
        elif entry["status"] == "pending_confirmation":
            lines.append(f"- Waiting for your confirmation: {entry['summary']}")
        else:
            lines.append(f"- {entry['tool']} failed: {entry.get('error') or 'unknown error'}")
    if not lines:
        return "I could not complete that request."
    return "Here is what was executed:\n" + "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool call handling inside the LLM loop
# ---------------------------------------------------------------------------


def _handle_tool_call(tc, conversation_id: int, pending: list[dict]) -> tuple[dict, dict]:
    """Validate and (if allowed) execute one tool call requested by the model.

    Returns (result_for_llm, entry_for_ui). Never raises for tool-level issues.
    """
    started = time.perf_counter()
    entry: dict = {
        "tool": tc.name,
        "arguments": None,
        "status": "error",
        "summary": "",
        "error": None,
        "duration_ms": 0,
    }

    def finish(result: dict, *, status: str, summary: str = "", error: str | None = None) -> tuple[dict, dict]:
        entry["status"] = status
        entry["summary"] = _excerpt(summary, 600) if summary else ""
        entry["error"] = _excerpt(error, 600) if error else None
        entry["duration_ms"] = int((time.perf_counter() - started) * 1000)
        _record_tool_activity(
            conversation_id,
            tc.name,
            entry["arguments"],
            status=status,
            summary=summary or None,
            error=error,
            duration_ms=entry["duration_ms"],
        )
        return result, entry

    # 1. Allowlist lookup — unknown tool names are never executed.
    spec = TOOL_REGISTRY.get(tc.name)
    if spec is None:
        message = (
            f"Tool '{tc.name}' is not available. Only these tools can be used: "
            f"{', '.join(sorted(TOOL_REGISTRY))}."
        )
        entry["arguments"] = {"_requested_tool": tc.name}
        return finish(error_result("unknown_tool", message), status="error", error=message)

    # 2. Parse + schema-validate the model's arguments.
    try:
        raw_args = parse_tool_arguments(tc.arguments)
        args = validate_arguments(spec, raw_args)
    except ToolError as exc:
        raw_preview = (tc.arguments or "")[:500]
        entry["arguments"] = raw_args if "raw_args" in locals() else {"_raw_arguments": raw_preview}
        return finish(error_result(exc.code, exc.message), status="error", error=exc.message)
    entry["arguments"] = args

    # 3. Destructive tools: never executed from the model loop. Create a
    #    PendingAction that the user must confirm through /api/chat/confirm.
    if spec.destructive:
        try:
            description = describe_tool_call(spec, args)
        except ToolError as exc:
            return finish(error_result(exc.code, exc.message), status="error", error=exc.message)

        action = PendingAction(
            conversation_id=conversation_id,
            tool_name=spec.name,
            arguments=args,
            description=description,
        )
        action.arguments = args
        db.session.add(action)
        commit_error = _safe_commit()
        if commit_error:
            return finish(error_result("internal_error", commit_error), status="error", error=commit_error)

        action_dict = action.to_dict()
        pending.append(action_dict)
        result = {
            "ok": False,
            "status": "confirmation_required",
            "action_id": action.id,
            "description": description,
            "message": (
                "Destructive action NOT executed yet. A confirmation card with Confirm and Cancel buttons "
                "is now shown to the user. Tell the user exactly what will be deleted and that they must "
                "click Confirm to proceed. Do not say it is done."
            ),
        }
        _, entry = finish(result, status="pending_confirmation", summary=description)
        entry["action_id"] = action.id
        return result, entry

    # 4. Execute the backend handler; commit only on success.
    result, elapsed_ms = timed_call_tool(spec, args, ToolContext(confirmed=False))
    if result.get("ok"):
        commit_error = _safe_commit()
        if commit_error:
            result = error_result("internal_error", commit_error)
    else:
        db.session.rollback()

    if result.get("ok"):
        return finish(result, status="success", summary=result.get("summary") or "")

    error = (result.get("error") or {}).get("message") or "The tool failed."
    return finish(result, status="error", error=error)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def run_agent(message, conversation_id=None) -> dict:
    """Process one natural-language instruction and return the assistant response."""
    text = clean_text(message, "message", required=True, max_length=4000)

    conversation: Conversation | None = None
    if conversation_id is not None and conversation_id != "":
        cid = validate_id(conversation_id, "conversation_id")
        conversation = db.session.get(Conversation, cid)
        if conversation is None:
            raise AgentError("not_found", f"Conversation #{cid} was not found.", 404)

    # History: previous user/assistant text messages (tool chatter is not replayed;
    # database state is the source of truth for follow-up turns).
    history: list[dict] = []
    if conversation is not None:
        history = [
            {"role": m.role, "content": m.content}
            for m in conversation.messages[-HISTORY_LIMIT:]
            if m.role in ("user", "assistant") and m.content.strip()
        ]
    else:
        conversation = Conversation(title=_make_title(text))
        db.session.add(conversation)
        db.session.flush()  # assign conversation.id

    db.session.add(Message(conversation_id=conversation.id, role="user", content=text))
    activity = AgentActivity(
        conversation_id=conversation.id,
        kind="instruction",
        instruction=text,
        status="in_progress",
    )
    db.session.add(activity)
    conversation.updated_at = utcnow()
    commit_error = _safe_commit()
    if commit_error:
        raise AgentError("internal_error", commit_error, 500)

    conversation_pk = conversation.id
    activity_id = activity.id
    started = time.perf_counter()

    ai = AIService(current_app.config)
    try:
        ai.require_configured()
    except AIServiceError as exc:
        _mark_instruction_error(activity_id, exc.message, started)
        raise AgentError(exc.code, exc.message, exc.status_code, details={"conversation_id": conversation_pk}) from exc

    messages: list[dict] = [{"role": "system", "content": build_system_prompt()}] + history + [
        {"role": "user", "content": text}
    ]
    tool_schemas = openai_tool_schemas()
    executions: list[dict] = []
    pending: list[dict] = []
    final_text: str | None = None

    try:
        for _round in range(MAX_TOOL_ROUNDS):
            response = ai.chat(messages, tools=tool_schemas, temperature=0.2, max_tokens=1500)

            if not response.tool_calls:
                content = (response.content or "").strip()
                if content:
                    final_text = content
                    break
                if executions or pending:
                    # The model did the work but returned no prose: state the facts ourselves.
                    final_text = _fallback_summary(executions)
                    break
                raise AIServiceError(
                    "ai_bad_response",
                    "The AI provider returned an empty response. Try rephrasing the instruction.",
                    502,
                )

            assistant_tool_calls = []
            for tc in response.tool_calls:
                call = {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": tc.arguments},
                }
                if tc.extra_content:
                    # Gemini (and possibly other providers) attach data such as a
                    # thought_signature that MUST be sent back with the tool call or
                    # the follow-up request is rejected with HTTP 400.
                    call["extra_content"] = tc.extra_content
                assistant_tool_calls.append(call)
            messages.append(
                {
                    "role": "assistant",
                    "content": response.content or "",
                    "tool_calls": assistant_tool_calls,
                }
            )
            for tc in response.tool_calls:
                result, entry = _handle_tool_call(tc, conversation_pk, pending)
                executions.append(entry)
                content = json.dumps(result, ensure_ascii=False, default=str)
                if len(content) > MAX_TOOL_CONTENT_CHARS:
                    content = content[:MAX_TOOL_CONTENT_CHARS] + " …[truncated]"
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": content})
        else:
            # The model kept requesting tools past the round limit.
            final_text = _fallback_summary(executions)
    except AIServiceError as exc:
        _mark_instruction_error(activity_id, exc.message, started)
        raise AgentError(
            exc.code,
            exc.message,
            exc.status_code,
            details={"conversation_id": conversation_pk, "tool_executions": executions},
        ) from exc

    if not final_text:
        final_text = _fallback_summary(executions)

    assistant_message = Message(conversation_id=conversation_pk, role="assistant", content=final_text)
    assistant_message.meta = {"tool_executions": executions, "pending_confirmations": pending}
    db.session.add(assistant_message)

    conversation = db.session.get(Conversation, conversation_pk)
    if conversation is not None:
        conversation.updated_at = utcnow()
    activity = db.session.get(AgentActivity, activity_id)
    if activity is not None:
        activity.status = "success"
        activity.result_summary = _excerpt(final_text, 600)
        activity.duration_ms = int((time.perf_counter() - started) * 1000)
    commit_error = _safe_commit()
    if commit_error:
        raise AgentError("internal_error", commit_error, 500, details={"conversation_id": conversation_pk})

    return {
        "conversation_id": conversation_pk,
        "conversation": conversation.to_dict() if conversation is not None else None,
        "message": assistant_message.to_dict(),
        "tool_executions": executions,
        "pending_confirmations": pending,
    }


# ---------------------------------------------------------------------------
# Explicit confirmation of destructive actions
# ---------------------------------------------------------------------------


def _append_confirmation_message(
    conversation_id: int,
    text: str,
    entry: dict,
    *,
    action_id: str,
    decision: str,
    description: str,
) -> None:
    message = Message(conversation_id=conversation_id, role="assistant", content=text)
    message.meta = {
        "tool_executions": [entry],
        "pending_confirmations": [],
        "confirmation": {"action_id": action_id, "decision": decision, "description": description},
    }
    db.session.add(message)
    conversation = db.session.get(Conversation, conversation_id)
    if conversation is not None:
        conversation.updated_at = utcnow()
    commit_error = _safe_commit()
    if commit_error:
        current_app.logger.error("Confirmation message for action %s could not be saved: %s", action_id, commit_error)


def resolve_pending_action(action_id, confirm) -> dict:
    """Execute or cancel a pending destructive action after explicit user confirmation."""
    if not isinstance(action_id, str) or not action_id.strip():
        raise ValidationError("action_id is required.", "action_id")
    if not isinstance(confirm, bool):
        raise ValidationError("confirm must be true or false.", "confirm")

    action = db.session.get(PendingAction, action_id.strip())
    if action is None:
        raise AgentError(
            "not_found",
            "This confirmation request was not found. It may have expired or already been handled.",
            404,
        )
    if action.status != "pending":
        raise AgentError("already_resolved", f"This action was already {action.status}.", 409)

    conversation_id = action.conversation_id
    description = action.description
    tool_name = action.tool_name
    stored_args = action.arguments

    # ---- Cancel ----------------------------------------------------------
    if not confirm:
        action.status = "cancelled"
        action.resolved_at = utcnow()
        commit_error = _safe_commit()
        if commit_error:
            raise AgentError("internal_error", commit_error, 500, details={"conversation_id": conversation_id})

        text = f"Cancelled: {description} was not performed."
        entry = {
            "tool": tool_name,
            "arguments": stored_args,
            "status": "cancelled",
            "summary": description,
            "error": None,
            "duration_ms": 0,
            "action_id": action_id,
        }
        _record_tool_activity(
            conversation_id, tool_name, stored_args, status="cancelled",
            summary=f"Cancelled by user: {description}", error=None, duration_ms=0,
        )
        _append_confirmation_message(
            conversation_id, text, entry, action_id=action_id, decision="cancelled", description=description
        )
        action = db.session.get(PendingAction, action_id)
        return {
            "conversation_id": conversation_id,
            "action": action.to_dict() if action else None,
            "executed": False,
            "message": text,
            "tool_execution": entry,
        }

    # ---- Confirm ---------------------------------------------------------
    spec = TOOL_REGISTRY.get(tool_name)
    if spec is None or not spec.destructive:
        action.status = "cancelled"
        action.resolved_at = utcnow()
        _safe_commit()
        raise AgentError(
            "invalid_action",
            "This pending action is not a recognised destructive operation and was cancelled.",
            409,
            details={"conversation_id": conversation_id},
        )

    # Re-validate the stored arguments immediately before execution.
    try:
        args = validate_arguments(spec, stored_args)
    except ToolError as exc:
        action.status = "cancelled"
        action.resolved_at = utcnow()
        _safe_commit()
        raise AgentError(exc.code, exc.message, 400, details={"conversation_id": conversation_id}) from None

    result, elapsed_ms = timed_call_tool(spec, args, ToolContext(confirmed=True))
    if result.get("ok"):
        commit_error = _safe_commit()
        if commit_error:
            result = error_result("internal_error", commit_error)
    else:
        db.session.rollback()

    if result.get("ok"):
        summary = result.get("summary") or "Action completed."
        action = db.session.get(PendingAction, action_id)
        if action is not None:
            action.status = "confirmed"
            action.resolved_at = utcnow()
            commit_error = _safe_commit()
            if commit_error:
                raise AgentError("internal_error", commit_error, 500, details={"conversation_id": conversation_id})
        entry = {
            "tool": spec.name,
            "arguments": args,
            "status": "success",
            "summary": summary,
            "error": None,
            "duration_ms": elapsed_ms,
            "action_id": action_id,
        }
        _record_tool_activity(
            conversation_id, spec.name, args, status="success",
            summary=summary, error=None, duration_ms=elapsed_ms,
        )
        _append_confirmation_message(
            conversation_id, summary, entry, action_id=action_id, decision="confirmed", description=description
        )
        action = db.session.get(PendingAction, action_id)
        return {
            "conversation_id": conversation_id,
            "action": action.to_dict() if action else None,
            "executed": True,
            "message": summary,
            "tool_execution": entry,
        }

    # The action was confirmed but failed (e.g. the record disappeared meanwhile).
    failure = result.get("error") or {}
    error_code = failure.get("code") or "tool_failed"
    error_message = failure.get("message") or "The action could not be completed."

    db.session.rollback()
    action = db.session.get(PendingAction, action_id)
    if action is not None and action.status == "pending":
        action.status = "cancelled"
        action.resolved_at = utcnow()
        _safe_commit()
    entry = {
        "tool": spec.name,
        "arguments": args,
        "status": "error",
        "summary": "",
        "error": error_message,
        "duration_ms": elapsed_ms,
        "action_id": action_id,
    }
    _record_tool_activity(
        conversation_id, spec.name, args, status="error",
        summary=None, error=error_message, duration_ms=elapsed_ms,
    )
    _append_confirmation_message(
        conversation_id, f"I couldn't complete that action: {error_message}", entry,
        action_id=action_id, decision="failed", description=description,
    )
    raise AgentError(
        error_code,
        error_message,
        409,
        details={"conversation_id": conversation_id, "action_id": action_id},
    )
