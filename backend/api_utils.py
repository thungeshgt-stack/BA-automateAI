"""Helpers for consistent JSON envelopes.

Success: {"ok": true, "data": ...}
Error:   {"ok": false, "error": {"code": "...", "message": "...", "field"?: "...", "details"?: {...}}}
"""

from __future__ import annotations

from flask import jsonify, request

from .validation import ValidationError


def ok(data=None, status: int = 200):
    payload: dict = {"ok": True}
    if data is not None:
        payload["data"] = data
    return jsonify(payload), status


def error_response(code: str, message: str, status: int = 400, *, field: str | None = None, details: dict | None = None):
    error: dict = {"code": code, "message": message}
    if field:
        error["field"] = field
    if details:
        error["details"] = details
    return jsonify({"ok": False, "error": error}), status


def json_body(*, required: bool = True) -> dict:
    """Return the request's JSON object or raise ValidationError."""
    data = request.get_json(silent=True)
    if data is None:
        if required:
            raise ValidationError("Request body must be valid JSON with Content-Type: application/json.")
        return {}
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object.")
    return data
