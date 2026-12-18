"""Main entry point for the application"""

from __future__ import annotations

import logging
import os
from datetime import timedelta

from flask import Flask
from flask_wtf import CSRFProtect

from routes import register_blueprints
from routes.admin_routes import admin_bp, get_admin_credentials
from routes.auth_routes import auth_bp
from routes.index_routes import MAX_UPLOAD_BYTES
from setup.auth import load_allow_remote, make_localhost_guard, require_login
from setup.config import log_startup_warnings
from setup.security_headers import init_security_headers

# Make startup/config warnings visible under waitress / flask run, which do not
# configure the root logger themselves. basicConfig is a no-op if logging is
# already set up (routes.expense_routes sets the root level to ERROR on import),
# so also give the setup.* loggers an explicit level.
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logging.getLogger("setup").setLevel(logging.INFO)

SESSION_LIFETIME = timedelta(hours=12)


def _env_flag(name: str) -> bool:
    """Return True if env var *name* is set to a truthy value."""
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def create_app() -> Flask:
    """Create and configure the Flask app."""
    app = Flask(__name__)  # pylint: disable=redefined-outer-name
    secret = os.environ.get("FLASK_SECRET_KEY")
    if not secret:
        logging.warning(
            "FLASK_SECRET_KEY is not set; using a random key. Sessions and CSRF "
            "tokens will be invalidated on every restart."
        )
    app.secret_key = secret.encode() if secret else os.urandom(24)
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # Off by default: the app is usually served over plain http on a LAN.
        SESSION_COOKIE_SECURE=_env_flag("FINANCE_SECURE_COOKIES"),
        PERMANENT_SESSION_LIFETIME=SESSION_LIFETIME,
        # Caps request bodies (Excel uploads); larger requests get a 413.
        MAX_CONTENT_LENGTH=MAX_UPLOAD_BYTES,
    )

    CSRFProtect(app)
    init_security_headers(app)

    register_blueprints(app)
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(auth_bp)

    allow_remote = load_allow_remote()
    app.before_request(make_localhost_guard(allow_remote))
    app.before_request(require_login)

    log_startup_warnings(allow_remote, get_admin_credentials())

    return app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "False").lower() in ("true", "1", "t")
    app.run(debug=debug_mode)
