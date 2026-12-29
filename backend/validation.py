"""Primitive validators shared by REST routes and AI tool handlers.

Every validator either returns a clean value or raises ValidationError with a
human-readable message and the offending field name.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Iterable

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ValidationError(Exception):
    def __init__(self, message: str, field: str | None = None):
        super().__init__(message)
        self.message = message
        self.field = field

    def to_dict(self) -> dict:
        data = {"message": self.message}
        if self.field:
            data["field"] = self.field
        return data


def is_blank(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def clean_text(
    value,
    field: str,
    *,
    required: bool = False,
    max_length: int = 255,
    lowercase: bool = False,
) -> str | None:
    """Strip and length-check a string. Blank optional values become None."""
    if is_blank(value):
        if required:
            raise ValidationError(f"{field} is required.", field)
        return None
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be text.", field)
    text = value.strip()
    if len(text) > max_length:
        raise ValidationError(f"{field} must be at most {max_length} characters.", field)
    if lowercase:
        text = text.lower()
    return text


def validate_email(value, field: str = "email") -> str | None:
    text = clean_text(value, field, max_length=200)
    if text is None:
        return None
    if not EMAIL_RE.match(text):
        raise ValidationError(f"{field} must be a valid email address.", field)
    local, domain = text.rsplit("@", 1)
    return f"{local}@{domain.lower()}"


def validate_enum(
    value,
    allowed: Iterable[str],
    field: str,
    *,
    default: str | None = None,
    required: bool = False,
) -> str | None:
    """Case-insensitive enum matching that returns the canonical spelling."""
    options = tuple(allowed)
    if is_blank(value):
        if default is not None:
            return default
        if required:
            raise ValidationError(f"{field} is required. Allowed values: {', '.join(options)}.", field)
        return None
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be one of: {', '.join(options)}.", field)
    lookup = {opt.lower(): opt for opt in options}
    canonical = lookup.get(value.strip().lower())
    if canonical is None:
        raise ValidationError(f"{field} must be one of: {', '.join(options)}.", field)
    return canonical


def parse_date(value, field: str = "due_date") -> date | None:
    """Parse an ISO date/datetime or a relative shortcut (today/tomorrow/yesterday)."""
    if is_blank(value):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a date in YYYY-MM-DD format.", field)
    raw = value.strip()
    today = date.today()
    shortcuts = {"today": today, "tomorrow": today + timedelta(days=1), "yesterday": today - timedelta(days=1)}
    if raw.lower() in shortcuts:
        return shortcuts[raw.lower()]
    try:
        if ISO_DATE_RE.match(raw):
            return date.fromisoformat(raw)
        # Accept ISO datetimes such as "2026-01-15T10:00:00Z" and keep the date part.
        normalized = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
        return datetime.fromisoformat(normalized).date()
    except ValueError:
        raise ValidationError(f"{field} must be a valid date in YYYY-MM-DD format.", field) from None


def validate_id(value, field: str = "id") -> int:
    if isinstance(value, bool):
        raise ValidationError(f"{field} must be a positive integer.", field)
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
    else:
        raise ValidationError(f"{field} must be a positive integer.", field)
    if number <= 0:
        raise ValidationError(f"{field} must be a positive integer.", field)
    return number


def reject_unknown_fields(data: dict, allowed: Iterable[str]) -> None:
    allowed_set = set(allowed)
    unknown = sorted(k for k in data.keys() if k not in allowed_set)
    if unknown:
        raise ValidationError(f"Unknown field(s): {', '.join(unknown)}.", unknown[0])
