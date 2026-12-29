"""Document Intelligence endpoints: /api/documents (optional module).

Upload + text extraction + key date/amount detection work without an AI key.
Summarisation requires a configured AI provider.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, current_app, request
from sqlalchemy.exc import SQLAlchemyError

from ..api_utils import error_response, ok
from ..extensions import db
from ..models.models import AgentActivity, Document
from ..services.ai_service import AIService, AIServiceError
from ..services.document_service import (
    ALLOWED_EXTENSIONS,
    DocumentExtractionError,
    extract_text,
    find_key_amounts,
    find_key_dates,
    summarize_document,
)
from ..validation import ValidationError

bp = Blueprint("documents", __name__, url_prefix="/api/documents")


def _not_found(document_id: int):
    return error_response("not_found", f"Document #{document_id} was not found.", 404)


def _record_summary_activity(document: Document, status: str, summary: str | None, error: str | None, started: float) -> None:
    db.session.add(
        AgentActivity(
            kind="tool",
            tool_name="summarize_document",
            arguments={"document_id": document.id, "filename": document.filename},
            result_summary=summary,
            status=status,
            error_message=error,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
    )
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Could not record document summary activity")


def _upload_dir() -> Path:
    folder = Path(current_app.config["UPLOAD_FOLDER"])
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@bp.get("")
def list_documents():
    documents = (
        db.session.execute(db.select(Document).order_by(Document.created_at.desc(), Document.id.desc()).limit(200))
        .scalars()
        .all()
    )
    return ok({"documents": [doc.to_dict() for doc in documents], "count": len(documents)})


@bp.post("")
def upload_document():
    if "file" not in request.files:
        raise ValidationError("Attach a file using the multipart form field named 'file'.", "file")
    upload = request.files["file"]
    raw_name = (upload.filename or "").strip()
    if not raw_name:
        raise ValidationError("Choose a file to upload.", "file")

    safe_name = Path(raw_name).name  # discard any directory components from the client
    extension = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    if extension not in ALLOWED_EXTENSIONS:
        raise ValidationError("Unsupported file type. Upload a PDF, TXT or MD file.", "file")

    data = upload.read()
    if not data:
        raise ValidationError("The uploaded file is empty.", "file")
    max_bytes = int(current_app.config.get("MAX_CONTENT_LENGTH") or 10 * 1024 * 1024)
    if len(data) > max_bytes:
        raise ValidationError(f"File is too large. Maximum size is {max_bytes // (1024 * 1024)} MB.", "file")

    try:
        text = extract_text(data, extension)
    except DocumentExtractionError as exc:
        raise ValidationError(str(exc), "file") from None
    text = text.strip()
    if not text:
        raise ValidationError(
            "No readable text was found in this file. Scanned PDFs without a text layer are not supported.",
            "file",
        )

    folder = _upload_dir()
    stored_name = f"{uuid4().hex}.{extension}"
    (folder / stored_name).write_bytes(data)

    document = Document(
        filename=safe_name[:255],
        stored_name=stored_name,
        file_type="pdf" if extension == "pdf" else "txt",
        size_bytes=len(data),
        extracted_text=text,
        analysis_status="extracted",
    )
    document.key_dates_json = json.dumps(find_key_dates(text), ensure_ascii=False)
    document.key_amounts_json = json.dumps(find_key_amounts(text), ensure_ascii=False)
    db.session.add(document)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        (folder / stored_name).unlink(missing_ok=True)
        current_app.logger.exception("Failed to save document record")
        return error_response("database_error", "The document could not be saved. Please try again.", 500)
    return ok({"document": document.to_dict()}, 201)


@bp.get("/<int:document_id>")
def get_document(document_id: int):
    document = db.session.get(Document, document_id)
    if document is None:
        return _not_found(document_id)
    return ok({"document": document.to_dict(include_text=True)})


@bp.post("/<int:document_id>/summarize")
def summarize(document_id: int):
    document = db.session.get(Document, document_id)
    if document is None:
        return _not_found(document_id)

    started = time.perf_counter()
    ai = AIService(current_app.config)
    try:
        summary = summarize_document(ai, document.filename, document.extracted_text)
    except AIServiceError as exc:
        _record_summary_activity(document, "error", None, exc.message, started)
        return error_response(exc.code, exc.message, exc.status_code)

    document.summary = summary
    document.analysis_status = "summarized"
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Failed to save document summary")
        return error_response("database_error", "The summary could not be saved. Please try again.", 500)

    _record_summary_activity(
        document,
        "success",
        f"Summarized document #{document.id} '{document.filename}' with AI.",
        None,
        started,
    )
    return ok({"document": document.to_dict()})


@bp.delete("/<int:document_id>")
def delete_document(document_id: int):
    document = db.session.get(Document, document_id)
    if document is None:
        return _not_found(document_id)
    stored_name = document.stored_name
    filename = document.filename
    db.session.delete(document)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Failed to delete document %s", document_id)
        return error_response("database_error", "The document could not be deleted. Please try again.", 500)

    stored_path = _upload_dir() / stored_name
    try:
        stored_path.unlink(missing_ok=True)
    except OSError:
        current_app.logger.exception("Document #%s was removed from the database but file %s could not be deleted", document_id, stored_name)
    return ok({"id": document_id, "filename": filename, "deleted": True})
