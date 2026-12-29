"""Predefined agent tools.

Security model
--------------
* The LLM may only *request* a tool by name. Names are looked up in
  TOOL_REGISTRY; anything else is rejected.
* Arguments are JSON, checked against each tool's JSON schema (types,
  required keys, enums, unknown keys) and then re-validated by the same
  cleaners the REST API uses before touching the database.
* No eval(), no exec(), no shell, no dynamically generated code.
* Destructive tools (delete_lead, delete_task) are listed with
  destructive=True. `call_tool` refuses to run them unless the caller passes
  a ToolContext(confirmed=True), which only the explicit-confirmation
  endpoint ever does.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Callable

from flask import current_app
from sqlalchemy import or_

from ..extensions import db
from ..models.models import (
    LEAD_STATUSES,
    TASK_PRIORITIES,
    TASK_STATUSES,
    EmailDraft,
    Lead,
    Task,
    iso_utc,
)
from ..services.ai_service import AIService, AIServiceError
from ..services.email_analyzer import analyze_email_text
from ..services.email_reply import EMAIL_TONES, generate_reply
from ..services.validators import clean_lead_fields, clean_task_fields
from ..validation import (
    ValidationError,
    clean_text,
    parse_date,
    validate_enum,
    validate_id,
)

LIST_LIMIT = 50


class ToolError(Exception):
    """A tool-level failure with a stable code and a message safe to show users."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ToolContext:
    """Per-call execution context. `confirmed` is True only after explicit user confirmation."""

    confirmed: bool = False


def ok_result(data: Any = None, summary: str = "") -> dict:
    result: dict[str, Any] = {"ok": True, "summary": summary}
    if data is not None:
        result["data"] = data
    return result


def error_result(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}}


# ---------------------------------------------------------------------------
# JSON-schema helpers for tool definitions
# ---------------------------------------------------------------------------


def _str(description: str, *, enum: tuple[str, ...] | None = None, nullable: bool = False,
         max_length: int | None = None) -> dict:
    schema: dict[str, Any] = {"type": ["string", "null"] if nullable else "string", "description": description}
    if enum:
        schema["enum"] = list(enum)
    if max_length:
        schema["maxLength"] = max_length
    return schema


def _int(description: str, *, nullable: bool = False) -> dict:
    return {"type": ["integer", "null"] if nullable else "integer", "description": description}


def _bool(description: str) -> dict:
    return {"type": "boolean", "description": description}


def _object(properties: dict[str, dict], required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


# ---------------------------------------------------------------------------
# Argument validation
# ---------------------------------------------------------------------------


def _coerce(key: str, value: Any, prop: dict, errors: list[str]) -> Any:
    declared = prop.get("type", "string")
    types = declared if isinstance(declared, list) else [declared]

    if value is None:
        if "null" in types:
            return None
        errors.append(f"'{key}' cannot be null")
        return None

    if "string" in types:
        if not isinstance(value, str):
            errors.append(f"'{key}' must be a string")
            return None
        if "enum" in prop:
            canonical = next((opt for opt in prop["enum"] if opt.lower() == value.strip().lower()), None)
            if canonical is None:
                errors.append(f"'{key}' must be one of: {', '.join(prop['enum'])}")
                return None
            value = canonical
        if prop.get("maxLength") and len(value) > prop["maxLength"]:
            errors.append(f"'{key}' must be at most {prop['maxLength']} characters")
            return None
        return value

    if "integer" in types:
        if isinstance(value, bool):
            errors.append(f"'{key}' must be an integer")
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.strip().lstrip("-").isdigit():
            return int(value.strip())
        if isinstance(value, float) and value.is_integer():
            return int(value)
        errors.append(f"'{key}' must be an integer")
        return None

    if "boolean" in types:
        if isinstance(value, bool):
            return value
        errors.append(f"'{key}' must be true or false")
        return None

    errors.append(f"'{key}' has an unsupported type in its schema")
    return None


def validate_arguments(spec: "ToolSpec", raw_args: Any) -> dict:
    """Validate raw arguments against the tool's schema. Returns cleaned args or raises ToolError."""
    if not isinstance(raw_args, dict):
        raise ToolError("invalid_arguments", "Tool arguments must be a JSON object.")
    schema = spec.parameters
    props: dict = schema.get("properties", {})
    errors: list[str] = []

    for key in schema.get("required", []):
        if key not in raw_args or raw_args[key] is None or (isinstance(raw_args[key], str) and not raw_args[key].strip()):
            errors.append(f"'{key}' is required")

    cleaned: dict[str, Any] = {}
    for key, value in raw_args.items():
        if key not in props:
            errors.append(f"'{key}' is not a recognised argument for {spec.name}")
            continue
        cleaned[key] = _coerce(key, value, props[key], errors)

    if errors:
        raise ToolError("invalid_arguments", "; ".join(errors))
    return cleaned


def parse_tool_arguments(raw: str | None) -> dict:
    """Parse the JSON string the LLM produced for tool arguments."""
    if raw is None or not str(raw).strip():
        return {}
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ToolError("invalid_arguments", f"Tool arguments were not valid JSON ({exc}).") from None
    if not isinstance(parsed, dict):
        raise ToolError("invalid_arguments", "Tool arguments must be a JSON object.")
    return parsed


# ---------------------------------------------------------------------------
# Lookup helpers
# ---------------------------------------------------------------------------


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def resolve_lead(lead_id: Any = None, name: Any = None) -> Lead:
    """Find a lead by id, exact name, or a unique partial name/company match."""
    if lead_id is not None:
        lid = validate_id(lead_id, "lead_id")
        lead = db.session.get(Lead, lid)
        if lead is None:
            raise ToolError("not_found", f"Lead #{lid} was not found.")
        return lead

    query = (name or "").strip() if isinstance(name, str) else ""
    if not query:
        raise ToolError("invalid_arguments", "Provide either lead_id or name to identify the lead.")

    leads = db.session.execute(db.select(Lead)).scalars().all()
    lowered = query.lower()

    exact = [lead for lead in leads if lead.name.lower() == lowered]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        ids = ", ".join(f"#{lead.id}" for lead in exact)
        raise ToolError("ambiguous", f"Multiple leads are named '{query}' ({ids}). Use lead_id to pick one.")

    partial = [
        lead
        for lead in leads
        if lowered in lead.name.lower() or (lead.company and lowered in lead.company.lower())
    ]
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        options = "; ".join(f"#{lead.id} {lead.name}" + (f" ({lead.company})" if lead.company else "") for lead in partial[:8])
        raise ToolError("ambiguous", f"'{query}' matches multiple leads: {options}. Ask the user which one, or use lead_id.")
    existing = ", ".join(f"{lead.name} (#{lead.id})" for lead in leads[:10])
    hint = f" Existing leads: {existing}." if existing else " There are no leads yet."
    raise ToolError("not_found", f"No lead matching '{query}' was found.{hint}")


def _get_task(task_id: Any) -> Task:
    tid = validate_id(task_id, "task_id")
    task = db.session.get(Task, tid)
    if task is None:
        raise ToolError("not_found", f"Task #{tid} was not found.")
    return task


def _short(value: Any, limit: int = 60) -> str:
    text = "" if value is None else str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ---------------------------------------------------------------------------
# CRM tool handlers
# ---------------------------------------------------------------------------


def _tool_create_lead(args: dict, ctx: ToolContext) -> dict:
    fields = clean_lead_fields(args, partial=False)
    lead = Lead(**fields)
    db.session.add(lead)
    db.session.flush()
    label = f"'{lead.name}'" + (f" from {lead.company}" if lead.company else "")
    return ok_result({"lead": lead.to_dict()}, f"Created lead #{lead.id} ({label}) with status {lead.status}.")


def _tool_list_leads(args: dict, ctx: ToolContext) -> dict:
    status = validate_enum(args.get("status"), LEAD_STATUSES, "status")
    search = clean_text(args.get("search"), "search", max_length=100)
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
    stmt = stmt.order_by(Lead.created_at.desc(), Lead.id.desc()).limit(LIST_LIMIT)
    leads = db.session.execute(stmt).scalars().all()
    parts = []
    if status:
        parts.append(f"status {status}")
    if search:
        parts.append(f"matching '{search}'")
    scope = f" ({', '.join(parts)})" if parts else ""
    summary = f"Found {len(leads)} lead(s){scope}."
    return ok_result({"leads": [lead.to_dict() for lead in leads], "count": len(leads)}, summary)


def _tool_update_lead(args: dict, ctx: ToolContext) -> dict:
    lead = resolve_lead(args.get("lead_id"), args.get("name"))
    changes = {key: args[key] for key in ("email", "company", "requirements", "status") if key in args}
    if not changes:
        raise ToolError("invalid_arguments", "Provide at least one field to update: email, company, requirements or status.")
    cleaned = clean_lead_fields(changes, partial=True)
    diffs = []
    for key, value in cleaned.items():
        old = getattr(lead, key)
        if old != value:
            setattr(lead, key, value)
            diffs.append(f"{key}: {_short(old) or '—'} → {_short(value) or '—'}")
    if not diffs:
        return ok_result({"lead": lead.to_dict()}, f"No changes needed for lead #{lead.id} ({lead.name}); the values already match.")
    db.session.flush()
    return ok_result({"lead": lead.to_dict()}, f"Updated lead #{lead.id} ({lead.name}): {'; '.join(diffs)}.")


def _change_lead_status(lead: Lead, status: str) -> dict:
    old = lead.status
    if old == status:
        return ok_result({"lead": lead.to_dict()}, f"Lead #{lead.id} ({lead.name}) is already {status}.")
    lead.status = status
    db.session.flush()
    return ok_result({"lead": lead.to_dict()}, f"Updated lead #{lead.id} ({lead.name}) status: {old} → {status}.")


def _tool_update_lead_status(args: dict, ctx: ToolContext) -> dict:
    lead = resolve_lead(args.get("lead_id"), args.get("name"))
    status = validate_enum(args.get("status"), LEAD_STATUSES, "status", required=True)
    return _change_lead_status(lead, status)


def _describe_delete_lead(args: dict) -> str:
    lead = resolve_lead(args.get("lead_id"), args.get("name"))
    company = f" from {lead.company}" if lead.company else ""
    return f"Delete lead #{lead.id}: {lead.name}{company} (status: {lead.status})"


def _tool_delete_lead(args: dict, ctx: ToolContext) -> dict:
    lead = resolve_lead(args.get("lead_id"), args.get("name"))
    snapshot = lead.to_dict()
    label = f"lead #{lead.id} ({lead.name}" + (f" from {lead.company})" if lead.company else ")")
    db.session.delete(lead)
    db.session.flush()
    return ok_result({"deleted_lead": snapshot}, f"Deleted {label}.")


# ---------------------------------------------------------------------------
# Task tool handlers
# ---------------------------------------------------------------------------


def _tool_create_task(args: dict, ctx: ToolContext) -> dict:
    fields = clean_task_fields(args, partial=False)
    task = Task(**fields)
    db.session.add(task)
    db.session.flush()
    extras = [f"priority {task.priority}"]
    if task.due_date:
        extras.append(f"due {task.due_date.isoformat()}")
    return ok_result({"task": task.to_dict()}, f"Created task #{task.id}: '{task.title}' ({', '.join(extras)}).")


def _tool_list_tasks(args: dict, ctx: ToolContext) -> dict:
    status = validate_enum(args.get("status"), TASK_STATUSES, "status")
    priority = validate_enum(args.get("priority"), TASK_PRIORITIES, "priority")
    stmt = db.select(Task)
    if status:
        stmt = stmt.where(Task.status == status)
    if priority:
        stmt = stmt.where(Task.priority == priority)
    stmt = stmt.order_by(Task.created_at.desc(), Task.id.desc()).limit(LIST_LIMIT)
    tasks = db.session.execute(stmt).scalars().all()
    parts = [p for p in (f"status {status}" if status else "", f"priority {priority}" if priority else "") if p]
    scope = f" ({', '.join(parts)})" if parts else ""
    return ok_result(
        {"tasks": [task.to_dict() for task in tasks], "count": len(tasks)},
        f"Found {len(tasks)} task(s){scope}.",
    )


def _tool_update_task(args: dict, ctx: ToolContext) -> dict:
    task = _get_task(args.get("task_id"))
    changes = {
        key: args[key]
        for key in ("title", "description", "priority", "status", "due_date")
        if key in args
    }
    if not changes:
        raise ToolError("invalid_arguments", "Provide at least one field to update: title, description, priority, status or due_date.")
    cleaned = clean_task_fields(changes, partial=True)

    diffs = []
    for key, value in cleaned.items():
        old = getattr(task, key)
        if old != value:
            setattr(task, key, value)
            shown_old = old.isoformat() if hasattr(old, "isoformat") else (_short(old) or "—")
            shown_new = value.isoformat() if hasattr(value, "isoformat") else (_short(value) or "—")
            diffs.append(f"{key}: {shown_old} → {shown_new}")
    if not diffs:
        return ok_result({"task": task.to_dict()}, f"No changes needed for task #{task.id}; the values already match.")
    db.session.flush()
    return ok_result({"task": task.to_dict()}, f"Updated task #{task.id} ({task.title}): {'; '.join(diffs)}.")


def _describe_delete_task(args: dict) -> str:
    task = _get_task(args.get("task_id"))
    return f"Delete task #{task.id}: '{task.title}' (status: {task.status}, priority: {task.priority})"


def _tool_delete_task(args: dict, ctx: ToolContext) -> dict:
    task = _get_task(args.get("task_id"))
    snapshot = task.to_dict()
    label = f"task #{task.id} ('{task.title}')"
    db.session.delete(task)
    db.session.flush()
    return ok_result({"deleted_task": snapshot}, f"Deleted {label}.")


# ---------------------------------------------------------------------------
# Email tool handlers
# ---------------------------------------------------------------------------


def _tool_analyze_email(args: dict, ctx: ToolContext) -> dict:
    email_text = clean_text(args.get("email_text"), "email_text", required=True, max_length=20000)
    subject = clean_text(args.get("subject"), "subject", max_length=300)
    analysis = analyze_email_text(email_text, subject)
    summary = (
        f"Analyzed email (rule-based): intent '{analysis['intent_label']}', "
        f"urgency {analysis['urgency']}, sentiment {analysis['sentiment']}."
    )
    return ok_result({"analysis": analysis}, summary)


def _tool_generate_email_reply(args: dict, ctx: ToolContext) -> dict:
    email_text = clean_text(args.get("email_text"), "email_text", required=True, max_length=20000)
    subject = clean_text(args.get("subject"), "subject", max_length=300)
    tone = validate_enum(args.get("tone"), EMAIL_TONES, "tone", default="Professional")
    instructions = clean_text(args.get("instructions"), "instructions", max_length=1000)
    sender_name = clean_text(args.get("sender_name"), "sender_name", max_length=120)

    ai = AIService(current_app.config)
    reply = generate_reply(
        ai,
        email_text=email_text,
        subject=subject,
        tone=tone,
        instructions=instructions,
        sender_name=sender_name,
    )
    draft = EmailDraft(
        subject=reply["subject"],
        original_email=email_text,
        body=reply["body"],
        tone=tone,
        source="ai",
    )
    draft.analysis = analyze_email_text(email_text, subject)
    db.session.add(draft)
    db.session.flush()
    return ok_result(
        {"draft": draft.to_dict()},
        f"Generated AI email draft #{draft.id} '{draft.subject}' (tone: {tone}) and saved it.",
    )


def _tool_list_email_drafts(args: dict, ctx: ToolContext) -> dict:
    limit = args.get("limit", 10)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ToolError("invalid_arguments", "'limit' must be an integer between 1 and 50.")
    drafts = db.session.execute(
        db.select(EmailDraft).order_by(EmailDraft.created_at.desc(), EmailDraft.id.desc()).limit(limit)
    ).scalars().all()
    items = [
        {
            "id": draft.id,
            "subject": draft.subject,
            "tone": draft.tone,
            "source": draft.source,
            "preview": _short(draft.body, 180),
            "created_at": iso_utc(draft.created_at),
        }
        for draft in drafts
    ]
    return ok_result({"drafts": items, "count": len(items)}, f"Found {len(items)} saved email draft(s).")


# ---------------------------------------------------------------------------
# Dashboard tool handler
# ---------------------------------------------------------------------------


def _tool_get_dashboard_stats(args: dict, ctx: ToolContext) -> dict:
    from ..services.analytics import build_dashboard

    dashboard = build_dashboard()
    s = dashboard["stats"]
    summary = (
        f"Leads: {s['leads']['total']} total ({s['leads']['new']} new, {s['leads']['converted']} converted). "
        f"Tasks: {s['tasks']['total']} total ({s['tasks']['pending']} pending, {s['tasks']['in_progress']} in progress, "
        f"{s['tasks']['completed']} completed). Email drafts: {s['email_drafts']['total']}. "
        f"AI instructions handled: {s['activity']['instructions']}."
    )
    return ok_result({"stats": s, "pipeline": dashboard["pipeline"]}, summary)


# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict
    handler: Callable[[dict, ToolContext], dict]
    destructive: bool = False
    # Builds a human-readable description of a destructive call for the confirmation card.
    describe: Callable[[dict], str] | None = None


_IDENTIFY_LEAD = {
    "lead_id": _int("ID of the lead, when known (preferred when the user or earlier results mention an ID)."),
    "name": _str("Customer/lead name (or company) to identify the lead when no ID is known, e.g. 'Rahul'."),
}

LEAD_PROPERTIES = {
    "name": _str("Customer's full name.", max_length=120),
    "email": _str("Email address.", max_length=200),
    "company": _str("Company name.", max_length=160),
    "requirements": _str("What the customer needs, in their own words.", max_length=4000),
    "status": _str("Lead status.", enum=LEAD_STATUSES),
}

TASK_PROPERTIES = {
    "title": _str("Short task title.", max_length=200),
    "description": _str("Optional details about the task.", max_length=4000),
    "priority": _str("Task priority.", enum=TASK_PRIORITIES),
    "status": _str("Task status.", enum=TASK_STATUSES),
    "due_date": _str(
        "Deadline as YYYY-MM-DD. Resolve relative dates like 'tomorrow' using today's date from the system prompt.",
        nullable=True,
    ),
}

TOOLS: list[ToolSpec] = [
    # ---- CRM ----
    ToolSpec(
        name="create_lead",
        description=(
            "Add a new customer lead / prospect to the CRM. Use when the user asks to add, create or save "
            "a customer, client, lead or prospect (e.g. 'Add a new customer named Rahul from ABC Constructions "
            "who needs a website'). Only include details the user actually provided."
        ),
        parameters=_object(LEAD_PROPERTIES, required=["name"]),
        handler=_tool_create_lead,
    ),
    ToolSpec(
        name="list_leads",
        description=(
            "List or search CRM leads. Use to show all leads, filter by status (New, Contacted, Qualified, "
            "Converted) or search by name, company, email or requirements. Also use to look up a lead's ID "
            "or current status before updating."
        ),
        parameters=_object(
            {
                "status": _str("Filter by exact lead status.", enum=LEAD_STATUSES),
                "search": _str("Text to search in name, company, email or requirements.", max_length=100),
            }
        ),
        handler=_tool_list_leads,
    ),
    ToolSpec(
        name="update_lead",
        description=(
            "Update details of an existing lead (email, company, requirements and/or status). Identify the lead "
            "with lead_id when known, otherwise with name (exact or unique partial match). Only pass the fields "
            "that should change."
        ),
        parameters=_object(
            {
                **_IDENTIFY_LEAD,
                "email": _str("New email address.", max_length=200),
                "company": _str("New company name.", max_length=160),
                "requirements": _str("New requirements text.", max_length=4000),
                "status": _str("New lead status.", enum=LEAD_STATUSES),
            }
        ),
        handler=_tool_update_lead,
    ),
    ToolSpec(
        name="update_lead_status",
        description=(
            "Change only the status of a lead (New, Contacted, Qualified, Converted). Example: "
            "'Update Rahul's status to Qualified'. Identify the lead by lead_id when known, otherwise by name."
        ),
        parameters=_object(
            {
                **_IDENTIFY_LEAD,
                "status": _str("The new lead status.", enum=LEAD_STATUSES),
            },
            required=["status"],
        ),
        handler=_tool_update_lead_status,
    ),
    ToolSpec(
        name="delete_lead",
        description=(
            "Permanently delete a lead. This is destructive: the backend will NOT delete immediately — it "
            "returns confirmation_required and the user must confirm in the UI. Never claim the lead was deleted "
            "after this call; say you have prepared the deletion and ask the user to confirm."
        ),
        parameters=_object(_IDENTIFY_LEAD),
        handler=_tool_delete_lead,
        destructive=True,
        describe=_describe_delete_lead,
    ),
    # ---- Tasks ----
    ToolSpec(
        name="create_task",
        description=(
            "Create a task / to-do / reminder with optional priority, status and deadline. Use when the user "
            "asks to create, add or remind about something (e.g. 'Create a high-priority task to follow up with "
            "Rahul tomorrow'). Compute due_date (YYYY-MM-DD) from today's date in the system prompt."
        ),
        parameters=_object(TASK_PROPERTIES, required=["title"]),
        handler=_tool_create_task,
    ),
    ToolSpec(
        name="list_tasks",
        description=(
            "List tasks, optionally filtered by status (Pending, In Progress, Completed) or priority (Low, Medium, High). "
            "Also use to find a task's ID before updating or deleting it."
        ),
        parameters=_object(
            {
                "status": _str("Filter by task status.", enum=TASK_STATUSES),
                "priority": _str("Filter by task priority.", enum=TASK_PRIORITIES),
            }
        ),
        handler=_tool_list_tasks,
    ),
    ToolSpec(
        name="update_task",
        description=(
            "Update an existing task: title, description, priority (Low/Medium/High), status (Pending/In Progress/"
            "Completed) or due_date (YYYY-MM-DD, or null to clear the deadline). Identify the task by task_id. "
            "Only pass the fields that should change."
        ),
        parameters=_object(
            {
                "task_id": _int("ID of the task to update."),
                **TASK_PROPERTIES,
            },
            required=["task_id"],
        ),
        handler=_tool_update_task,
    ),
    ToolSpec(
        name="delete_task",
        description=(
            "Permanently delete a task. This is destructive: the backend will NOT delete immediately — it returns "
            "confirmation_required and the user must confirm in the UI. Never claim the task was deleted after "
            "this call; ask the user to confirm."
        ),
        parameters=_object({"task_id": _int("ID of the task to delete.")}, required=["task_id"]),
        handler=_tool_delete_task,
        destructive=True,
        describe=_describe_delete_task,
    ),
    # ---- Email ----
    ToolSpec(
        name="analyze_email",
        description=(
            "Analyze an email's purpose (intent), urgency and sentiment using a deterministic rule-based analyzer "
            "(no LLM needed). Use when the user pastes an email and asks what it is about, how urgent it is, or "
            "what it means."
        ),
        parameters=_object(
            {
                "email_text": _str("The full text of the incoming email.", max_length=20000),
                "subject": _str("The email subject, if known.", max_length=300),
            },
            required=["email_text"],
        ),
        handler=_tool_analyze_email,
    ),
    ToolSpec(
        name="generate_email_reply",
        description=(
            "Write a professional email reply to an incoming email using the AI model and save it as an email "
            "draft in the database. Returns the draft ID, subject and full reply body. Requires a configured AI "
            "provider. Include the user's email text and any tone/instructions they gave."
        ),
        parameters=_object(
            {
                "email_text": _str("The full text of the email being replied to.", max_length=20000),
                "subject": _str("Subject line of the incoming email, if known.", max_length=300),
                "tone": _str("Desired tone of the reply.", enum=EMAIL_TONES),
                "instructions": _str("Extra instructions from the user (e.g. 'mention our 2-week delivery').", max_length=1000),
                "sender_name": _str("Name the reply should be signed with.", max_length=120),
            },
            required=["email_text"],
        ),
        handler=_tool_generate_email_reply,
    ),
    ToolSpec(
        name="list_email_drafts",
        description="List saved email drafts (newest first) with IDs, subjects and previews.",
        parameters=_object({"limit": _int("How many drafts to return (1-50, default 10).")}),
        handler=_tool_list_email_drafts,
    ),
    # ---- Dashboard ----
    ToolSpec(
        name="get_dashboard_stats",
        description=(
            "Get live business statistics from the database: lead counts by status, task counts by status, "
            "email draft count and AI activity counts. Use for questions like 'How is the business doing?', "
            "'How many leads do we have?', 'Give me a summary'."
        ),
        parameters=_object({}),
        handler=_tool_get_dashboard_stats,
    ),
]

TOOL_REGISTRY: dict[str, ToolSpec] = {spec.name: spec for spec in TOOLS}


def openai_tool_schemas() -> list[dict]:
    """Tool definitions in the format expected by OpenAI-compatible chat completions."""
    return [
        {
            "type": "function",
            "function": {
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.parameters,
            },
        }
        for spec in TOOLS
    ]


def describe_tool_call(spec: ToolSpec, args: dict) -> str:
    """Human-readable description of a (validated) destructive call for the confirmation card."""
    if spec.describe is None:
        return f"{spec.name} with {json.dumps(args, ensure_ascii=False, default=str)}"
    try:
        return spec.describe(args)
    except (ToolError, ValidationError) as exc:
        message = exc.message if hasattr(exc, "message") else str(exc)
        raise ToolError(getattr(exc, "code", "validation_error"), message) from None


def call_tool(spec: ToolSpec, args: dict, ctx: ToolContext) -> dict:
    """Execute a validated tool call. Always returns a result dict; never raises."""
    if spec.destructive and not ctx.confirmed:
        return error_result(
            "confirmation_required",
            "This action is destructive and requires explicit user confirmation. It was not executed.",
        )
    try:
        return spec.handler(args, ctx)
    except ToolError as exc:
        db.session.rollback()
        return error_result(exc.code, exc.message)
    except ValidationError as exc:
        db.session.rollback()
        return error_result("validation_error", exc.message)
    except AIServiceError as exc:
        db.session.rollback()
        return error_result(exc.code, exc.message)
    except Exception:  # noqa: BLE001 - last-resort guard for the agent loop; logged with traceback
        db.session.rollback()
        current_app.logger.exception("Unexpected error while executing tool %s", spec.name)
        return error_result(
            "internal_error",
            f"The tool '{spec.name}' failed because of an unexpected server error. The action was not completed.",
        )


def timed_call_tool(spec: ToolSpec, args: dict, ctx: ToolContext) -> tuple[dict, int]:
    """Run call_tool and measure its duration in milliseconds."""
    started = time.perf_counter()
    result = call_tool(spec, args, ctx)
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return result, elapsed_ms
