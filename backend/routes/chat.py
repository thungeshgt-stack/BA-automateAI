"""AI agent chat + conversation history endpoints."""

from __future__ import annotations

from flask import Blueprint, current_app
from sqlalchemy.exc import SQLAlchemyError

from ..agent.orchestrator import AgentError, resolve_pending_action, run_agent
from ..api_utils import error_response, json_body, ok
from ..extensions import db
from ..models.models import AgentActivity, Conversation
from ..validation import reject_unknown_fields

bp = Blueprint("chat", __name__, url_prefix="/api")


def _agent_error(exc: AgentError):
    return error_response(exc.code, exc.message, exc.status_code, details=exc.details)


@bp.post("/chat")
def chat():
    data = json_body()
    reject_unknown_fields(data, ("message", "conversation_id"))
    try:
        result = run_agent(data.get("message"), data.get("conversation_id"))
    except AgentError as exc:
        return _agent_error(exc)
    return ok(result)


@bp.post("/chat/confirm")
def chat_confirm():
    data = json_body()
    reject_unknown_fields(data, ("action_id", "confirm"))
    try:
        result = resolve_pending_action(data.get("action_id"), data.get("confirm"))
    except AgentError as exc:
        return _agent_error(exc)
    return ok(result)


@bp.get("/conversations")
def list_conversations():
    conversations = (
        db.session.execute(
            db.select(Conversation).order_by(Conversation.updated_at.desc(), Conversation.id.desc()).limit(100)
        )
        .scalars()
        .all()
    )
    return ok({"conversations": [c.to_dict() for c in conversations], "count": len(conversations)})


@bp.get("/conversations/<int:conversation_id>")
def get_conversation(conversation_id: int):
    conversation = db.session.get(Conversation, conversation_id)
    if conversation is None:
        return error_response("not_found", f"Conversation #{conversation_id} was not found.", 404)
    return ok(
        {
            "conversation": conversation.to_dict(),
            "messages": [m.to_dict() for m in conversation.messages],
            "pending_actions": [
                a.to_dict()
                for a in sorted(conversation.pending_actions, key=lambda a: a.created_at)
            ],
        }
    )


@bp.delete("/conversations/<int:conversation_id>")
def delete_conversation(conversation_id: int):
    conversation = db.session.get(Conversation, conversation_id)
    if conversation is None:
        return error_response("not_found", f"Conversation #{conversation_id} was not found.", 404)
    try:
        # Keep the activity history, but detach it from the deleted conversation.
        db.session.execute(
            db.update(AgentActivity)
            .where(AgentActivity.conversation_id == conversation_id)
            .values(conversation_id=None)
        )
        db.session.delete(conversation)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Failed to delete conversation %s", conversation_id)
        return error_response("database_error", "The conversation could not be deleted. Please try again.", 500)
    return ok({"id": conversation_id, "deleted": True})
