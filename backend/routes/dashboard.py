"""Dashboard analytics, activity history, health and settings endpoints."""

from __future__ import annotations

from flask import Blueprint, current_app, request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .. import __version__
from ..agent.tools import TOOL_REGISTRY
from ..api_utils import error_response, ok
from ..models.models import ACTIVITY_KINDS, ACTIVITY_STATUSES, AgentActivity
from ..extensions import db
from ..services.ai_service import AIService, AIServiceError, public_ai_status
from ..services.analytics import build_dashboard
from ..validation import ValidationError, validate_enum

bp = Blueprint("dashboard", __name__, url_prefix="/api")


@bp.get("/health")
def health():
    database_ok = True
    try:
        db.session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        database_ok = False
        current_app.logger.exception("Health check: database query failed")
    payload = {
        "status": "ok" if database_ok else "degraded",
        "database": "connected" if database_ok else "error",
        "ai": public_ai_status(current_app.config)["configured"],
        "version": __version__,
    }
    return ok(payload, 200 if database_ok else 503)


@bp.get("/dashboard")
def dashboard():
    return ok(build_dashboard())


@bp.get("/activities")
def activities():
    try:
        limit_raw = request.args.get("limit", "50")
        if not str(limit_raw).strip().isdigit():
            raise ValidationError("limit must be an integer between 1 and 200.", "limit")
        limit = max(1, min(200, int(limit_raw)))
        kind = validate_enum(request.args.get("kind"), ACTIVITY_KINDS, "kind")
        status = validate_enum(request.args.get("status"), ACTIVITY_STATUSES, "status")
        tool = request.args.get("tool", "").strip() or None
    except ValidationError as exc:
        return error_response("validation_error", exc.message, 400, field=exc.field)

    stmt = db.select(AgentActivity)
    if kind:
        stmt = stmt.where(AgentActivity.kind == kind)
    if status:
        stmt = stmt.where(AgentActivity.status == status)
    if tool:
        stmt = stmt.where(AgentActivity.tool_name == tool)
    stmt = stmt.order_by(AgentActivity.created_at.desc(), AgentActivity.id.desc()).limit(limit)
    rows = db.session.execute(stmt).scalars().all()
    return ok(
        {
            "activities": [row.to_dict() for row in rows],
            "count": len(rows),
            "filters": {"kind": kind, "status": status, "tool": tool, "limit": limit},
        }
    )


@bp.get("/ai/status")
def ai_status():
    return ok(public_ai_status(current_app.config))


@bp.post("/ai/test")
def ai_test():
    ai = AIService(current_app.config)
    try:
        result = ai.test_connection()
    except AIServiceError as exc:
        return error_response(exc.code, exc.message, exc.status_code)
    return ok(result)


@bp.get("/settings")
def settings():
    database_uri = current_app.config.get("SQLALCHEMY_DATABASE_URI", "")
    location = database_uri[len("sqlite:///"):] if database_uri.startswith("sqlite:///") else "configured via DATABASE_URL"
    destructive = sorted(name for name, spec in TOOL_REGISTRY.items() if spec.destructive)
    return ok(
        {
            "app": {"name": "GT Automate AI", "version": __version__},
            "ai": public_ai_status(current_app.config),
            "database": {"engine": "sqlite", "location": location, "persistent": True},
            "uploads": {
                "folder": current_app.config.get("UPLOAD_FOLDER"),
                "max_file_mb": round(current_app.config.get("MAX_CONTENT_LENGTH", 0) / (1024 * 1024), 1),
            },
            "safety": {
                "tools": sorted(TOOL_REGISTRY),
                "destructive_tools": destructive,
                "confirmation_required": True,
                "arbitrary_code_execution": False,
            },
        }
    )
