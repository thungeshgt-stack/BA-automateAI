"""Database initialisation helpers."""

from __future__ import annotations

import sqlite3

from sqlalchemy import event
from sqlalchemy.engine import Engine

from ..extensions import db


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
    """SQLite ignores FOREIGN KEY constraints unless this pragma is enabled."""
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def init_db(app) -> None:
    """Create all tables for the given Flask app (idempotent)."""
    with app.app_context():
        # Import models so they are registered on db.metadata before create_all.
        from . import models  # noqa: F401

        db.create_all()
