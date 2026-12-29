"""Start GT Automate AI locally.

Usage (from the project root, with the virtual environment active):

    python run.py

Then open http://127.0.0.1:5000 in your browser.
"""

from backend.app import configure_logging, create_app

app = create_app()

if __name__ == "__main__":
    configure_logging()
    app.run(
        host=app.config["HOST"],
        port=app.config["PORT"],
        debug=bool(app.config.get("DEBUG")),
    )
