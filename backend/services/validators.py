"""Resource-level payload cleaners.

Used by REST routes (with `partial=False` for POST and `partial=True` for
PATCH/PUT) and by the agent tools, so a payload accepted from the UI and the
same payload coming from the LLM are held to identical rules.

Each cleaner returns a dict containing only the recognised fields. For partial
updates, only keys present in the input are returned.
"""

from __future__ import annotations

from ..models.models import (
    DRAFT_SOURCES,
    LEAD_STATUSES,
    TASK_PRIORITIES,
    TASK_STATUSES,
)
from ..validation import (
    ValidationError,
    clean_text,
    parse_date,
    reject_unknown_fields,
    validate_email,
    validate_enum,
)

LEAD_FIELDS = ("name", "email", "company", "requirements", "status")
TASK_FIELDS = ("title", "description", "priority", "status", "due_date")
DRAFT_FIELDS = ("subject", "original_email", "body", "tone", "source")


def ensure_mapping(data) -> dict:
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object.")
    return data


def clean_lead_fields(data: dict, *, partial: bool = False) -> dict:
    data = ensure_mapping(data)
    reject_unknown_fields(data, LEAD_FIELDS)
    cleaned: dict = {}

    if not partial or "name" in data:
        # Present means non-blank is required, both on create and on update.
        cleaned["name"] = clean_text(data.get("name"), "name", required=True, max_length=120)
    if "email" in data:
        cleaned["email"] = validate_email(data.get("email"))
    if "company" in data:
        cleaned["company"] = clean_text(data.get("company"), "company", max_length=160)
    if "requirements" in data:
        cleaned["requirements"] = clean_text(data.get("requirements"), "requirements", max_length=4000)
    if not partial or "status" in data:
        default = None if partial else "New"
        cleaned["status"] = validate_enum(
            data.get("status"), LEAD_STATUSES, "status", default=default, required=partial
        )
    return cleaned


def clean_task_fields(data: dict, *, partial: bool = False) -> dict:
    data = ensure_mapping(data)
    reject_unknown_fields(data, TASK_FIELDS)
    cleaned: dict = {}

    if not partial or "title" in data:
        # Present means non-blank is required, both on create and on update.
        cleaned["title"] = clean_text(data.get("title"), "title", required=True, max_length=200)
    if "description" in data:
        cleaned["description"] = clean_text(data.get("description"), "description", max_length=4000)
    if not partial or "priority" in data:
        default = None if partial else "Medium"
        cleaned["priority"] = validate_enum(
            data.get("priority"), TASK_PRIORITIES, "priority", default=default, required=partial
        )
    if not partial or "status" in data:
        default = None if partial else "Pending"
        cleaned["status"] = validate_enum(
            data.get("status"), TASK_STATUSES, "status", default=default, required=partial
        )
    if "due_date" in data:
        # An explicit null/empty string clears the deadline.
        cleaned["due_date"] = parse_date(data.get("due_date"), "due_date")
    return cleaned


def clean_email_draft_fields(data: dict, *, partial: bool = False) -> dict:
    data = ensure_mapping(data)
    reject_unknown_fields(data, DRAFT_FIELDS)
    cleaned: dict = {}

    if not partial or "subject" in data:
        subject = clean_text(data.get("subject"), "subject", max_length=300)
        cleaned["subject"] = subject or ""
    if "original_email" in data:
        cleaned["original_email"] = clean_text(
            data.get("original_email"), "original_email", max_length=20000
        )
    if not partial or "body" in data:
        cleaned["body"] = clean_text(data.get("body"), "body", required=True, max_length=20000)
    if "tone" in data:
        cleaned["tone"] = clean_text(data.get("tone"), "tone", max_length=40)
    if not partial or "source" in data:
        default = None if partial else "manual"
        cleaned["source"] = validate_enum(
            data.get("source"), DRAFT_SOURCES, "source", default=default, required=partial
        )
    return cleaned
