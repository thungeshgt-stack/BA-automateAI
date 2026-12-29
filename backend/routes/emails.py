"""AI Email Assistant endpoints: /api/emails

* POST /api/emails/analyze   rule-based intent/urgency analysis (no AI key needed)
* POST /api/emails/generate  LLM reply generation (needs AI provider) -> saved draft
* POST /api/emails           save a manual draft (no AI key needed)
* GET/PUT/PATCH/DELETE       manage saved drafts
"""

from __future__ import annotations

import time

from flask import Blueprint, current_app, request
from sqlalchemy import or_
from sqlalchemy.exc import SQLAlchemyError

from ..api_utils import error_response, json_body, ok
from ..extensions import db
from ..models.models import AgentActivity, EmailDraft
from ..services.ai_service import AIService, AIServiceError
from ..services.email_analyzer import analyze_email_text
from ..services.email_reply import EMAIL_TONES, generate_reply
from ..services.validators import clean_email_draft_fields
from ..validation import (
    ValidationError,
    clean_text,
    reject_unknown_fields,
    validate_enum,
)

bp = Blueprint("emails", __name__, url_prefix="/api/emails")

GENERATE_FIELDS = ("email_text", "subject", "tone", "instructions", "sender_name", "sender_title", "company")


def _not_found(draft_id: int):
    return error_response("not_found", f"Email draft #{draft_id} was not found.", 404)


def _record_generation(arguments: dict, status: str, summary: str | None, error: str | None, started: float) -> None:
    """Record Email Assistant generation in the activity history as a tool execution."""
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    db.session.add(
        AgentActivity(
            kind="tool",
            tool_name="generate_email_reply",
            arguments=arguments,
            result_summary=summary,
            status=status,
            error_message=error,
            duration_ms=elapsed_ms,
        )
    )
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Could not record email generation activity")


@bp.get("")
def list_drafts():
    search = clean_text(request.args.get("search"), "search", max_length=100)
    stmt = db.select(EmailDraft)
    if search:
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        stmt = stmt.where(
            or_(
                EmailDraft.subject.ilike(pattern, escape="\\"),
                EmailDraft.body.ilike(pattern, escape="\\"),
                EmailDraft.original_email.ilike(pattern, escape="\\"),
            )
        )
    stmt = stmt.order_by(EmailDraft.created_at.desc(), EmailDraft.id.desc()).limit(200)
    drafts = db.session.execute(stmt).scalars().all()
    return ok({"drafts": [d.to_dict() for d in drafts], "count": len(drafts), "tones": list(EMAIL_TONES)})


@bp.post("")
def create_draft():
    data = json_body()
    fields = clean_email_draft_fields(data, partial=False)
    draft = EmailDraft(**fields)
    db.session.add(draft)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Failed to save email draft")
        return error_response("database_error", "The draft could not be saved. Please try again.", 500)
    return ok({"draft": draft.to_dict()}, 201)


@bp.post("/analyze")
def analyze_email():
    """Rule-based analysis — works without any AI provider."""
    data = json_body()
    reject_unknown_fields(data, ("email_text", "subject"))
    email_text = clean_text(data.get("email_text"), "email_text", required=True, max_length=20000)
    subject = clean_text(data.get("subject"), "subject", max_length=300)
    analysis = analyze_email_text(email_text, subject)
    return ok({"analysis": analysis})


@bp.post("/generate")
def generate_email():
    """Generate a reply with the configured LLM and save it as a draft."""
    data = json_body()
    reject_unknown_fields(data, GENERATE_FIELDS)
    email_text = clean_text(data.get("email_text"), "email_text", required=True, max_length=20000)
    subject = clean_text(data.get("subject"), "subject", max_length=300)
    tone = validate_enum(data.get("tone"), EMAIL_TONES, "tone", default="Professional")
    instructions = clean_text(data.get("instructions"), "instructions", max_length=1000)
    sender_name = clean_text(data.get("sender_name"), "sender_name", max_length=120)
    sender_title = clean_text(data.get("sender_title"), "sender_title", max_length=120)
    company = clean_text(data.get("company"), "company", max_length=160)

    started = time.perf_counter()
    activity_args = {
        "subject": subject,
        "tone": tone,
        "instructions": instructions,
        "email_excerpt": email_text[:160] + ("…" if len(email_text) > 160 else ""),
    }
    try:
        ai = AIService(current_app.config)
        reply = generate_reply(
            ai,
            email_text=email_text,
            subject=subject,
            tone=tone,
            instructions=instructions,
            sender_name=sender_name,
            sender_title=sender_title,
            company=company,
        )
    except AIServiceError as exc:
        _record_generation(activity_args, "error", None, exc.message, started)
        return error_response(exc.code, exc.message, exc.status_code)

    analysis = analyze_email_text(email_text, subject)
    draft = EmailDraft(
        subject=reply["subject"],
        original_email=email_text,
        body=reply["body"],
        tone=tone,
        source="ai",
    )
    draft.analysis = analysis
    db.session.add(draft)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Failed to save generated email draft")
        return error_response("database_error", "The generated reply could not be saved. Please try again.", 500)

    _record_generation(
        activity_args,
        "success",
        f"Generated email draft #{draft.id} '{draft.subject}' (tone: {tone}) from the Email Assistant.",
        None,
        started,
    )
    return ok({"draft": draft.to_dict(), "analysis": analysis}, 201)


@bp.get("/<int:draft_id>")
def get_draft(draft_id: int):
    draft = db.session.get(EmailDraft, draft_id)
    if draft is None:
        return _not_found(draft_id)
    return ok({"draft": draft.to_dict()})


@bp.route("/<int:draft_id>", methods=["PUT", "PATCH"])
def update_draft(draft_id: int):
    draft = db.session.get(EmailDraft, draft_id)
    if draft is None:
        return _not_found(draft_id)
    data = json_body()
    reject_unknown_fields(data, ("subject", "body", "tone", "original_email"))
    cleaned = clean_email_draft_fields(data, partial=True)
    if not cleaned:
        raise ValidationError("No fields to update. Provide at least one of: subject, body, tone, original_email.")
    for key, value in cleaned.items():
        setattr(draft, key, value)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Failed to update email draft %s", draft_id)
        return error_response("database_error", "The draft could not be updated. Please try again.", 500)
    return ok({"draft": draft.to_dict()})


@bp.delete("/<int:draft_id>")
def delete_draft(draft_id: int):
    draft = db.session.get(EmailDraft, draft_id)
    if draft is None:
        return _not_found(draft_id)
    snapshot = draft.to_dict()
    db.session.delete(draft)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Failed to delete email draft %s", draft_id)
        return error_response("database_error", "The draft could not be deleted. Please try again.", 500)
    return ok({"deleted": snapshot, "id": draft_id})
