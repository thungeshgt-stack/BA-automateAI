"""SQLAlchemy models for GT Automate AI.

Every table has an integer (or UUID string for pending actions) primary key,
timestamps, and foreign keys where a relationship exists. JSON-like payloads
(tool arguments, analysis results, message metadata) are stored as JSON text
for SQLite portability and exposed as Python objects through helper properties.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timezone

from ..extensions import db

# ---------------------------------------------------------------------------
# Constants (single source of truth, shared by validators, tools and routes)
# ---------------------------------------------------------------------------

LEAD_STATUSES = ("New", "Contacted", "Qualified", "Converted")
TASK_PRIORITIES = ("Low", "Medium", "High")
TASK_STATUSES = ("Pending", "In Progress", "Completed")
DRAFT_SOURCES = ("ai", "manual")
MESSAGE_ROLES = ("user", "assistant")
ACTIVITY_KINDS = ("instruction", "tool")
ACTIVITY_STATUSES = ("in_progress", "success", "error", "pending_confirmation", "cancelled")
PENDING_STATUSES = ("pending", "confirmed", "cancelled")
DOCUMENT_TYPES = ("pdf", "txt")


def utcnow() -> datetime:
    """Current UTC time as a naive datetime (SQLite stores naive datetimes)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso_utc(value: datetime | None) -> str | None:
    """Serialise a naive-UTC datetime as an ISO-8601 string with a 'Z' suffix."""
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.isoformat(timespec="seconds") + "Z"


def _loads(raw: str | None, fallback):
    if not raw:
        return fallback
    return json.loads(raw)


def _dumps(value) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, default=str)


def _in_clause(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{v}'" for v in values)
    return f"{column} IN ({quoted})"


# ---------------------------------------------------------------------------
# Conversations & messages
# ---------------------------------------------------------------------------


class Conversation(db.Model):
    __tablename__ = "conversations"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), nullable=False, default="New conversation")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    messages = db.relationship(
        "Message",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.id",
    )
    pending_actions = db.relationship(
        "PendingAction",
        back_populates="conversation",
        cascade="all, delete-orphan",
    )

    def to_dict(self, include_messages: bool = False) -> dict:
        data = {
            "id": self.id,
            "title": self.title,
            "created_at": iso_utc(self.created_at),
            "updated_at": iso_utc(self.updated_at),
            "message_count": len(self.messages),
        }
        if include_messages:
            data["messages"] = [m.to_dict() for m in self.messages]
        return data


class Message(db.Model):
    __tablename__ = "messages"

    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(
        db.Integer, db.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role = db.Column(db.String(16), nullable=False)
    content = db.Column(db.Text, nullable=False)
    # JSON: {"tool_executions": [...], "pending_confirmations": [...]}
    meta_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        db.CheckConstraint(_in_clause("role", MESSAGE_ROLES), name="ck_message_role"),
    )

    conversation = db.relationship("Conversation", back_populates="messages")

    @property
    def meta(self) -> dict:
        return _loads(self.meta_json, {}) or {}

    @meta.setter
    def meta(self, value: dict | None) -> None:
        self.meta_json = _dumps(value) if value else None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "role": self.role,
            "content": self.content,
            "meta": self.meta,
            "created_at": iso_utc(self.created_at),
        }


class PendingAction(db.Model):
    """A destructive tool call waiting for explicit user confirmation."""

    __tablename__ = "pending_actions"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    conversation_id = db.Column(
        db.Integer, db.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tool_name = db.Column(db.String(64), nullable=False)
    arguments_json = db.Column(db.Text, nullable=False, default="{}")
    description = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pending")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    resolved_at = db.Column(db.DateTime, nullable=True)

    __table_args__ = (
        db.CheckConstraint(_in_clause("status", PENDING_STATUSES), name="ck_pending_status"),
    )

    conversation = db.relationship("Conversation", back_populates="pending_actions")

    @property
    def arguments(self) -> dict:
        return _loads(self.arguments_json, {}) or {}

    @arguments.setter
    def arguments(self, value: dict) -> None:
        self.arguments_json = _dumps(value or {})

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "tool_name": self.tool_name,
            "arguments": self.arguments,
            "description": self.description,
            "status": self.status,
            "created_at": iso_utc(self.created_at),
            "resolved_at": iso_utc(self.resolved_at),
        }


# ---------------------------------------------------------------------------
# CRM
# ---------------------------------------------------------------------------


class Lead(db.Model):
    __tablename__ = "leads"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(200), nullable=True)
    company = db.Column(db.String(160), nullable=True)
    requirements = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="New", index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.CheckConstraint(_in_clause("status", LEAD_STATUSES), name="ck_lead_status"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "company": self.company,
            "requirements": self.requirements,
            "status": self.status,
            "created_at": iso_utc(self.created_at),
            "updated_at": iso_utc(self.updated_at),
        }


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------


class Task(db.Model):
    __tablename__ = "tasks"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    priority = db.Column(db.String(10), nullable=False, default="Medium", index=True)
    status = db.Column(db.String(20), nullable=False, default="Pending", index=True)
    due_date = db.Column(db.Date, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.CheckConstraint(_in_clause("priority", TASK_PRIORITIES), name="ck_task_priority"),
        db.CheckConstraint(_in_clause("status", TASK_STATUSES), name="ck_task_status"),
    )

    @property
    def is_overdue(self) -> bool:
        return self.due_date is not None and self.status != "Completed" and self.due_date < date.today()

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "priority": self.priority,
            "status": self.status,
            "due_date": self.due_date.isoformat() if self.due_date else None,
            "is_overdue": self.is_overdue,
            "created_at": iso_utc(self.created_at),
            "updated_at": iso_utc(self.updated_at),
        }


# ---------------------------------------------------------------------------
# Email drafts
# ---------------------------------------------------------------------------


class EmailDraft(db.Model):
    __tablename__ = "email_drafts"

    id = db.Column(db.Integer, primary_key=True)
    subject = db.Column(db.String(300), nullable=False, default="")
    original_email = db.Column(db.Text, nullable=True)
    body = db.Column(db.Text, nullable=False)
    tone = db.Column(db.String(40), nullable=True)
    source = db.Column(db.String(20), nullable=False, default="manual")
    # JSON: rule-based analysis of the incoming email (intent, urgency, ...)
    analysis_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.CheckConstraint(_in_clause("source", DRAFT_SOURCES), name="ck_draft_source"),
    )

    @property
    def analysis(self) -> dict | None:
        return _loads(self.analysis_json, None)

    @analysis.setter
    def analysis(self, value: dict | None) -> None:
        self.analysis_json = _dumps(value) if value else None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "subject": self.subject,
            "original_email": self.original_email,
            "body": self.body,
            "tone": self.tone,
            "source": self.source,
            "analysis": self.analysis,
            "created_at": iso_utc(self.created_at),
            "updated_at": iso_utc(self.updated_at),
        }


# ---------------------------------------------------------------------------
# Agent activity history
# ---------------------------------------------------------------------------


class AgentActivity(db.Model):
    """One row per user instruction and one row per tool execution."""

    __tablename__ = "agent_activities"

    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(
        db.Integer, db.ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    kind = db.Column(db.String(20), nullable=False, index=True)  # 'instruction' | 'tool'
    instruction = db.Column(db.Text, nullable=True)  # user instruction (kind='instruction')
    tool_name = db.Column(db.String(64), nullable=True)  # (kind='tool')
    arguments_json = db.Column(db.Text, nullable=True)
    result_summary = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(24), nullable=False, default="success", index=True)
    error_message = db.Column(db.Text, nullable=True)
    duration_ms = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    __table_args__ = (
        db.CheckConstraint(_in_clause("kind", ACTIVITY_KINDS), name="ck_activity_kind"),
        db.CheckConstraint(_in_clause("status", ACTIVITY_STATUSES), name="ck_activity_status"),
    )

    @property
    def arguments(self) -> dict | None:
        return _loads(self.arguments_json, None)

    @arguments.setter
    def arguments(self, value: dict | None) -> None:
        self.arguments_json = _dumps(value) if value is not None else None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "kind": self.kind,
            "instruction": self.instruction,
            "tool_name": self.tool_name,
            "arguments": self.arguments,
            "result_summary": self.result_summary,
            "status": self.status,
            "error_message": self.error_message,
            "duration_ms": self.duration_ms,
            "created_at": iso_utc(self.created_at),
        }


# ---------------------------------------------------------------------------
# Documents (optional module)
# ---------------------------------------------------------------------------


class Document(db.Model):
    __tablename__ = "documents"

    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(255), nullable=False)
    stored_name = db.Column(db.String(255), nullable=False, unique=True)
    file_type = db.Column(db.String(10), nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False, default=0)
    extracted_text = db.Column(db.Text, nullable=False, default="")
    summary = db.Column(db.Text, nullable=True)
    key_dates_json = db.Column(db.Text, nullable=True)
    key_amounts_json = db.Column(db.Text, nullable=True)
    analysis_status = db.Column(db.String(20), nullable=False, default="extracted")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.CheckConstraint(_in_clause("file_type", DOCUMENT_TYPES), name="ck_document_type"),
    )

    @property
    def key_dates(self) -> list:
        return _loads(self.key_dates_json, []) or []

    @property
    def key_amounts(self) -> list:
        return _loads(self.key_amounts_json, []) or []

    def to_dict(self, include_text: bool = False) -> dict:
        data = {
            "id": self.id,
            "filename": self.filename,
            "file_type": self.file_type,
            "size_bytes": self.size_bytes,
            "summary": self.summary,
            "key_dates": self.key_dates,
            "key_amounts": self.key_amounts,
            "analysis_status": self.analysis_status,
            "created_at": iso_utc(self.created_at),
            "updated_at": iso_utc(self.updated_at),
        }
        if include_text:
            data["extracted_text"] = self.extracted_text
        return data
