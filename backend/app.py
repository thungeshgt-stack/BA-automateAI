"""Flask application factory for GT Automate AI."""

from __future__ import annotations

import logging
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from . import __version__
from .api_utils import error_response
from .config import BASE_DIR, Config, ensure_sqlite_dir
from .extensions import db
from .models import init_db
from .services.ai_service import AIServiceError
from .validation import ValidationError

FRONTEND_DIR = BASE_DIR / "frontend"

_HTTP_ERROR_CODES = {
    400: ("bad_request", "The request could not be understood."),
    404: ("not_found", "The requested resource was not found."),
    405: ("method_not_allowed", "This HTTP method is not allowed for this endpoint."),
    413: ("payload_too_large", "The request is too large. The maximum upload size is 10 MB."),
    415: ("unsupported_media_type", "Unsupported content type."),
}


def create_app(test_config: dict | None = None) -> Flask:
    """Create and configure the Flask application.

    `test_config` overrides any config values (used by the pytest fixtures to
    point at a temporary database and uploads folder).
    """
    app = Flask(__name__, static_folder=str(FRONTEND_DIR), static_url_path="/static")
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    app.json.sort_keys = False

    # Make sure the SQLite folder and upload folder exist before use.
    ensure_sqlite_dir(app.config["SQLALCHEMY_DATABASE_URI"])
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    init_db(app)

    # Blueprints
    from .routes import chat, dashboard, documents, emails, leads, tasks

    for module in (chat, dashboard, documents, emails, leads, tasks):
        app.register_blueprint(module.bp)

    # ------------------------------------------------------------------
    # Frontend (single-page app)
    # ------------------------------------------------------------------
    @app.get("/")
    def index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    # ------------------------------------------------------------------
    # Consistent JSON error handling
    # ------------------------------------------------------------------
    @app.errorhandler(ValidationError)
    def handle_validation_error(exc: ValidationError):
        return error_response("validation_error", exc.message, 400, field=exc.field)

    @app.errorhandler(AIServiceError)
    def handle_ai_error(exc: AIServiceError):
        return error_response(exc.code, exc.message, exc.status_code)

    @app.errorhandler(HTTPException)
    def handle_http_error(exc: HTTPException):
        if request.path.startswith("/api/"):
            code, message = _HTTP_ERROR_CODES.get(
                exc.code, ("http_error", exc.description or "The request failed.")
            )
            return error_response(code, message, exc.code or 500)
        return exc

    @app.errorhandler(Exception)
    def handle_unexpected_error(exc: Exception):
        # Logged with full traceback; never silently swallowed.
        app.logger.exception("Unhandled error on %s %s", request.method, request.path)
        return error_response("internal_error", "An unexpected server error occurred.", 500)

    @app.get("/api/meta")
    def meta():
        return jsonify({"ok": True, "data": {"name": "GT Automate AI", "version": __version__}})

    return app


def configure_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
