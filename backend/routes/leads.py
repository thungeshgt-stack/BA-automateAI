"""CRM lead endpoints: /api/leads"""

from __future__ import annotations

from flask import Blueprint, current_app, request
from sqlalchemy import or_
from sqlalchemy.exc import SQLAlchemyError

from ..api_utils import error_response, json_body, ok
from ..extensions import db
from ..models.models import LEAD_STATUSES, Lead
from ..services.validators import clean_lead_fields
from ..validation import ValidationError, clean_text, validate_enum

bp = Blueprint("leads", __name__, url_prefix="/api/leads")

MAX_LIST = 500


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _not_found(lead_id: int):
    return error_response("not_found", f"Lead #{lead_id} was not found.", 404)


@bp.get("")
def list_leads():
    try:
        status = validate_enum(request.args.get("status"), LEAD_STATUSES, "status")
        search = clean_text(request.args.get("search"), "search", max_length=100)
    except ValidationError as exc:
        return error_response("validation_error", exc.message, 400, field=exc.field)

    stmt = db.select(Lead)
    if status:
        stmt = stmt.where(Lead.status == status)
    if search:
        pattern = f"%{_escape_like(search)}%"
        stmt = stmt.where(
            or_(
                Lead.name.ilike(pattern, escape="\\"),
                Lead.company.ilike(pattern, escape="\\"),
                Lead.email.ilike(pattern, escape="\\"),
                Lead.requirements.ilike(pattern, escape="\\"),
            )
        )
    stmt = stmt.order_by(Lead.created_at.desc(), Lead.id.desc()).limit(MAX_LIST)
    leads = db.session.execute(stmt).scalars().all()
    return ok(
        {
            "leads": [lead.to_dict() for lead in leads],
            "count": len(leads),
            "filters": {"status": status, "search": search},
            "statuses": list(LEAD_STATUSES),
        }
    )


@bp.post("")
def create_lead():
    data = json_body()
    fields = clean_lead_fields(data, partial=False)
    lead = Lead(**fields)
    db.session.add(lead)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Failed to create lead")
        return error_response("database_error", "The lead could not be saved. Please try again.", 500)
    return ok({"lead": lead.to_dict()}, 201)


@bp.get("/<int:lead_id>")
def get_lead(lead_id: int):
    lead = db.session.get(Lead, lead_id)
    if lead is None:
        return _not_found(lead_id)
    return ok({"lead": lead.to_dict()})


@bp.route("/<int:lead_id>", methods=["PUT", "PATCH"])
def update_lead(lead_id: int):
    lead = db.session.get(Lead, lead_id)
    if lead is None:
        return _not_found(lead_id)
    data = json_body()
    cleaned = clean_lead_fields(data, partial=True)
    if not cleaned:
        raise ValidationError("No fields to update. Provide at least one of: name, email, company, requirements, status.")
    for key, value in cleaned.items():
        setattr(lead, key, value)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Failed to update lead %s", lead_id)
        return error_response("database_error", "The lead could not be updated. Please try again.", 500)
    return ok({"lead": lead.to_dict()})


@bp.delete("/<int:lead_id>")
def delete_lead(lead_id: int):
    lead = db.session.get(Lead, lead_id)
    if lead is None:
        return _not_found(lead_id)
    snapshot = lead.to_dict()
    db.session.delete(lead)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Failed to delete lead %s", lead_id)
        return error_response("database_error", "The lead could not be deleted. Please try again.", 500)
    return ok({"deleted": snapshot, "id": lead_id})
