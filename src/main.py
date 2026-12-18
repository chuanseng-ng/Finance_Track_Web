"""Main entry point for the application"""

from __future__ import annotations

import logging
import os

from flask import Flask
from flask_wtf import CSRFProtect

from routes import register_blueprints
from routes.admin_routes import admin_bp, get_admin_credentials
from routes.auth_routes import auth_bp
from setup.auth import load_allow_remote, make_localhost_guard, require_login
from setup.config import log_startup_warnings

# Make startup/config warnings visible under waitress / flask run, which do not
# configure the root logger themselves. basicConfig is a no-op if logging is
# already set up (routes.expense_routes sets the root level to ERROR on import),
# so also give the setup.* loggers an explicit level.
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logging.getLogger("setup").setLevel(logging.INFO)


def create_app() -> Flask:
    """Create and configure the Flask app."""
    app = Flask(__name__)  # pylint: disable=redefined-outer-name
    secret = os.environ.get("FLASK_SECRET_KEY")
    app.secret_key = secret.encode() if secret else os.urandom(24)

    CSRFProtect(app)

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
