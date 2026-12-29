"""Application configuration.

All secrets and environment-specific values are read from environment
variables (or a local, git-ignored `.env` file). Nothing secret is ever
hard-coded here.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Project root = folder that contains backend/, frontend/, tests/ ...
BASE_DIR = Path(__file__).resolve().parent.parent

# Load `.env` from the project root if it exists. Real environment variables
# take precedence (override=False).
load_dotenv(BASE_DIR / ".env", override=False)

DEFAULT_DB_PATH = BASE_DIR / "backend" / "data" / "gt_automate.db"
DEFAULT_UPLOAD_DIR = BASE_DIR / "uploads"


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


class Config:
    SECRET_KEY = _env("SECRET_KEY", "dev-secret-change-me")

    # --- Database ---------------------------------------------------------
    SQLALCHEMY_DATABASE_URI = _env("DATABASE_URL") or f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # --- Uploads ----------------------------------------------------------
    UPLOAD_FOLDER = _env("UPLOAD_FOLDER") or str(DEFAULT_UPLOAD_DIR)
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 10 MB

    # --- AI provider (the application's own LLM credentials) --------------
    AI_PROVIDER = _env("AI_PROVIDER", "deepseek").lower()
    AI_API_KEY = _env("AI_API_KEY")
    AI_MODEL = _env("AI_MODEL")
    AI_BASE_URL = _env("AI_BASE_URL")
    AI_TIMEOUT = float(_env("AI_TIMEOUT", "60") or 60)

    # --- Server -----------------------------------------------------------
    HOST = _env("HOST", "127.0.0.1")
    PORT = int(_env("PORT", "5000") or 5000)
    DEBUG = _env("FLASK_DEBUG", "0").lower() in ("1", "true", "yes", "on")


def ensure_sqlite_dir(database_uri: str) -> None:
    """Create the parent directory of a file-based SQLite database."""
    prefix = "sqlite:///"
    if not database_uri.startswith(prefix):
        return
    raw_path = database_uri[len(prefix):]
    if not raw_path or raw_path == ":memory:":
        return
    Path(raw_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
