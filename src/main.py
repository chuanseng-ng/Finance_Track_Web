"""Main entry point for the application"""

from __future__ import annotations

import os

from flask import Flask
from flask_wtf import CSRFProtect

from routes import register_blueprints
from routes.admin_routes import admin_bp
from routes.auth_routes import auth_bp
from setup.auth import load_allow_remote, make_localhost_guard, require_login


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

    return app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "False").lower() in ("true", "1", "t")
    app.run(debug=debug_mode)
