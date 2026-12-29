"""Live dashboard statistics computed from the database on every request."""

from __future__ import annotations

from datetime import date

from flask import current_app
from sqlalchemy import func

from ..extensions import db
from ..models.models import (
    LEAD_STATUSES,
    TASK_PRIORITIES,
    TASK_STATUSES,
    AgentActivity,
    Conversation,
    Document,
    EmailDraft,
    Lead,
    Message,
    PendingAction,
    Task,
    iso_utc,
    utcnow,
)
from .ai_service import public_ai_status


def _count_by(model, column) -> dict:
    rows = db.session.execute(db.select(column, func.count(model.id)).group_by(column)).all()
    return {value: count for value, count in rows}


def build_dashboard() -> dict:
    lead_counts = _count_by(Lead, Lead.status)
    task_counts = _count_by(Task, Task.status)
    priority_counts = _count_by(Task, Task.priority)
    draft_sources = _count_by(EmailDraft, EmailDraft.source)

    leads_total = sum(lead_counts.values())
    tasks_total = sum(task_counts.values())

    overdue = db.session.execute(
        db.select(func.count(Task.id)).where(Task.due_date.is_not(None), Task.due_date < date.today(), Task.status != "Completed")
    ).scalar_one()

    instructions_total = db.session.execute(
        db.select(func.count(AgentActivity.id)).where(AgentActivity.kind == "instruction")
    ).scalar_one()
    tool_total = db.session.execute(
        db.select(func.count(AgentActivity.id)).where(AgentActivity.kind == "tool")
    ).scalar_one()
    errors_total = db.session.execute(
        db.select(func.count(AgentActivity.id)).where(AgentActivity.status == "error")
    ).scalar_one()
    pending_total = db.session.execute(
        db.select(func.count(PendingAction.id)).where(PendingAction.status == "pending")
    ).scalar_one()

    stats = {
        "leads": {
            "total": leads_total,
            "new": lead_counts.get("New", 0),
            "contacted": lead_counts.get("Contacted", 0),
            "qualified": lead_counts.get("Qualified", 0),
            "converted": lead_counts.get("Converted", 0),
        },
        "tasks": {
            "total": tasks_total,
            "pending": task_counts.get("Pending", 0),
            "in_progress": task_counts.get("In Progress", 0),
            "completed": task_counts.get("Completed", 0),
            "overdue": overdue,
            "high_priority": priority_counts.get("High", 0),
        },
        "email_drafts": {
            "total": sum(draft_sources.values()),
            "ai_generated": draft_sources.get("ai", 0),
            "manual": draft_sources.get("manual", 0),
        },
        "documents": {
            "total": db.session.execute(db.select(func.count(Document.id))).scalar_one(),
        },
        "conversations": {
            "total": db.session.execute(db.select(func.count(Conversation.id))).scalar_one(),
            "messages": db.session.execute(db.select(func.count(Message.id))).scalar_one(),
        },
        "activity": {
            "instructions": instructions_total,
            "tool_executions": tool_total,
            "errors": errors_total,
            "pending_confirmations": pending_total,
        },
    }

    pipeline = [
        {
            "status": status,
            "count": lead_counts.get(status, 0),
            "percent": round((lead_counts.get(status, 0) / leads_total) * 100, 1) if leads_total else 0.0,
        }
        for status in LEAD_STATUSES
    ]

    recent_activities = (
        db.session.execute(
            db.select(AgentActivity)
            .where(AgentActivity.kind == "instruction")
            .order_by(AgentActivity.created_at.desc(), AgentActivity.id.desc())
            .limit(8)
        )
        .scalars()
        .all()
    )
    recent_tools = (
        db.session.execute(
            db.select(AgentActivity)
            .where(AgentActivity.kind == "tool")
            .order_by(AgentActivity.created_at.desc(), AgentActivity.id.desc())
            .limit(8)
        )
        .scalars()
        .all()
    )
    recent_leads = (
        db.session.execute(db.select(Lead).order_by(Lead.created_at.desc(), Lead.id.desc()).limit(5)).scalars().all()
    )
    upcoming_tasks = (
        db.session.execute(
            db.select(Task)
            .where(Task.status != "Completed")
            .order_by(Task.due_date.is_(None), Task.due_date.asc(), Task.created_at.desc())
            .limit(5)
        )
        .scalars()
        .all()
    )

    return {
        "stats": stats,
        "pipeline": pipeline,
        "task_priorities": [{"priority": p, "count": priority_counts.get(p, 0)} for p in TASK_PRIORITIES],
        "task_statuses": [{"status": s, "count": task_counts.get(s, 0)} for s in TASK_STATUSES],
        "recent_activities": [row.to_dict() for row in recent_activities],
        "recent_tool_executions": [row.to_dict() for row in recent_tools],
        "recent_leads": [lead.to_dict() for lead in recent_leads],
        "upcoming_tasks": [task.to_dict() for task in upcoming_tasks],
        "ai": public_ai_status(current_app.config),
        "generated_at": iso_utc(utcnow()),
    }
