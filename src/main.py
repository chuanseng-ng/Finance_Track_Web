"""Main entry point for the application"""

from __future__ import annotations

import logging
import os
from datetime import timedelta

from flask import Flask
from flask_wtf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

from repository import categories
from repository.common import MAX_TEXT_LENGTH
from routes import register_blueprints
from routes.admin_routes import admin_bp, get_admin_credentials, get_app_credentials
from routes.auth_routes import auth_bp
from routes.errors import register_error_pages
from routes.index_routes import MAX_UPLOAD_BYTES
from routes.trash_routes import purge_expired_quietly
from setup import clock, setup_stg
from setup.auth import (
    load_allow_remote,
    load_trusted_proxies,
    make_localhost_guard,
    require_login,
    warn_on_untrusted_proxy,
)
from setup.config import log_startup_warnings
from setup.home_currency import home_currency
from setup.i18n import init_i18n
from setup.money import format_money
from setup.security_headers import init_security_headers
from setup.setup_db import ensure_database

logger = logging.getLogger(__name__)

# The app's own top-level packages; their INFO messages (startup diagnostics,
# config notices) are shown, while third-party libraries stay at WARNING.
_APP_LOGGERS = ("main", "setup", "routes", "repository", "db_import")

SESSION_LIFETIME = timedelta(hours=12)
SESSION_COOKIE_NAME = "finance_session"


def _env_flag(name: str) -> bool:
    """Return True if env var *name* is set to a truthy value."""
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def configure_logging() -> None:
    """Send log records to stderr unless the host already configured logging.

    Called from create_app() (not at import time), so importing a module never
    changes global logging. waitress / ``flask run`` do not configure the root
    logger themselves; basicConfig is a no-op when handlers already exist
    (e.g. under pytest or a host app), and only the app's own loggers get an
    explicit INFO level.
    """
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    for name in _APP_LOGGERS:
        app_logger = logging.getLogger(name)
        if app_logger.level == logging.NOTSET:
            app_logger.setLevel(logging.INFO)


def create_app() -> Flask:
    """Create and configure the Flask app."""
    configure_logging()
    app = Flask(__name__)  # pylint: disable=redefined-outer-name
    secret = os.environ.get("FLASK_SECRET_KEY")
    if not secret:
        logger.warning(
            "FLASK_SECRET_KEY is not set; using a random key. Sessions and CSRF "
            "tokens will be invalidated on every restart."
        )
    app.secret_key = secret.encode() if secret else os.urandom(24)
    app.config.update(
        # A name of its own: browsers share cookies across ports of one host,
        # so another app on the same NAS using Flask's default "session"
        # cookie would overwrite this one and break login/CSRF.
        SESSION_COOKIE_NAME=SESSION_COOKIE_NAME,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # Off by default: the app is usually served over plain http on a LAN.
        SESSION_COOKIE_SECURE=_env_flag("FINANCE_SECURE_COOKIES"),
        PERMANENT_SESSION_LIFETIME=SESSION_LIFETIME,
        # Caps request bodies (Excel uploads); larger requests get a 413.
        MAX_CONTENT_LENGTH=MAX_UPLOAD_BYTES,
    )

    CSRFProtect(app)
    init_i18n(app)
    init_security_headers(app)

    register_blueprints(app)
    # The listed categories, for the category drop-downs (called only by the
    # templates that render one).
    app.jinja_env.globals["category_names"] = categories.names
    app.jinja_env.globals["currency_choices"] = setup_stg.currency_choices
    app.jinja_env.globals["home_currency"] = home_currency
    app.jinja_env.globals["max_text_length"] = MAX_TEXT_LENGTH
    app.jinja_env.globals["timezone_info"] = clock.timezone_info
    app.jinja_env.filters["money"] = format_money
    app.jinja_env.filters["short_date"] = clock.short_date
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(auth_bp)
    register_error_pages(app)

    # Behind N reverse proxies, take the client address and scheme from the
    # last N X-Forwarded-For / X-Forwarded-Proto entries, so the localhost
    # guard, the login rate limit and the logs see the real client.
    trusted_proxies = load_trusted_proxies()
    if trusted_proxies:
        app.wsgi_app = ProxyFix(  # type: ignore[method-assign]
            app.wsgi_app, x_for=trusted_proxies, x_proto=trusted_proxies
        )
    else:
        app.before_request(warn_on_untrusted_proxy)

    allow_remote = load_allow_remote()
    app.before_request(make_localhost_guard(allow_remote))
    app.before_request(require_login)

    log_startup_warnings(
        allow_remote, get_admin_credentials(), trusted_proxies, get_app_credentials()
    )

    # One-time merge of legacy per-year DB files into finance.db. A refused
    # merge (e.g. a file the cents guard rejects) stops startup loudly; the
    # legacy files are left untouched.
    try:
        ensure_database()
    except Exception:
        logger.critical(
            "Could not set up the database (legacy per-year files were left "
            "untouched); fix the error below and restart.",
            exc_info=True,
        )
        raise

    # Drop rows soft-deleted more than RETENTION_DAYS ago (also done on each
    # dashboard and /deleted load, for long-running processes).
    purge_expired_quietly()

    return app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "False").lower() in ("true", "1", "t")
    app.run(debug=debug_mode)
