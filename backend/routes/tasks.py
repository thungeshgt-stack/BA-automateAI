"""Task endpoints: /api/tasks"""

from __future__ import annotations

from flask import Blueprint, current_app, request
from sqlalchemy.exc import SQLAlchemyError

from ..api_utils import error_response, json_body, ok
from ..extensions import db
from ..models.models import TASK_PRIORITIES, TASK_STATUSES, Task
from ..services.validators import clean_task_fields
from ..validation import ValidationError, validate_enum

bp = Blueprint("tasks", __name__, url_prefix="/api/tasks")

MAX_LIST = 500


def _not_found(task_id: int):
    return error_response("not_found", f"Task #{task_id} was not found.", 404)


@bp.get("")
def list_tasks():
    try:
        status = validate_enum(request.args.get("status"), TASK_STATUSES, "status")
        priority = validate_enum(request.args.get("priority"), TASK_PRIORITIES, "priority")
    except ValidationError as exc:
        return error_response("validation_error", exc.message, 400, field=exc.field)

    stmt = db.select(Task)
    if status:
        stmt = stmt.where(Task.status == status)
    if priority:
        stmt = stmt.where(Task.priority == priority)
    # Open tasks first (Pending, In Progress), then Completed; newest first inside each group.
    status_rank = db.case(
        (Task.status == "Pending", 0),
        (Task.status == "In Progress", 1),
        else_=2,
    )
    stmt = stmt.order_by(status_rank, Task.created_at.desc(), Task.id.desc()).limit(MAX_LIST)
    tasks = db.session.execute(stmt).scalars().all()
    return ok(
        {
            "tasks": [task.to_dict() for task in tasks],
            "count": len(tasks),
            "filters": {"status": status, "priority": priority},
            "statuses": list(TASK_STATUSES),
            "priorities": list(TASK_PRIORITIES),
        }
    )


@bp.post("")
def create_task():
    data = json_body()
    fields = clean_task_fields(data, partial=False)
    task = Task(**fields)
    db.session.add(task)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Failed to create task")
        return error_response("database_error", "The task could not be saved. Please try again.", 500)
    return ok({"task": task.to_dict()}, 201)


@bp.get("/<int:task_id>")
def get_task(task_id: int):
    task = db.session.get(Task, task_id)
    if task is None:
        return _not_found(task_id)
    return ok({"task": task.to_dict()})


@bp.route("/<int:task_id>", methods=["PUT", "PATCH"])
def update_task(task_id: int):
    task = db.session.get(Task, task_id)
    if task is None:
        return _not_found(task_id)
    data = json_body()
    cleaned = clean_task_fields(data, partial=True)
    if not cleaned:
        raise ValidationError(
            "No fields to update. Provide at least one of: title, description, priority, status, due_date."
        )
    for key, value in cleaned.items():
        setattr(task, key, value)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Failed to update task %s", task_id)
        return error_response("database_error", "The task could not be updated. Please try again.", 500)
    return ok({"task": task.to_dict()})


@bp.delete("/<int:task_id>")
def delete_task(task_id: int):
    task = db.session.get(Task, task_id)
    if task is None:
        return _not_found(task_id)
    snapshot = task.to_dict()
    db.session.delete(task)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Failed to delete task %s", task_id)
        return error_response("database_error", "The task could not be deleted. Please try again.", 500)
    return ok({"deleted": snapshot, "id": task_id})
