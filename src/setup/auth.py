"""Security helpers: localhost guard and app-wide login gate."""

import os
import yaml
from flask import request, session, redirect, url_for, abort
from werkzeug.security import check_password_hash

_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "../cfg/user_config.yaml")

_EXEMPT_ENDPOINTS = {"auth.login", "admin.login", "static"}


def load_allow_remote():
    """Return True if non-localhost access is explicitly permitted in config."""
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as fh:
            config = yaml.safe_load(fh) or {}
        return bool(config.get("allow_remote", False))
    except FileNotFoundError:
        return False


def verify_credentials(username, password):
    """Return True if username/password match the configured admin credentials."""
    import routes.admin_routes as _admin  # late import so monkeypatching works in tests

    if _admin.ADMIN_USERNAME is None or _admin.ADMIN_PASSWORD_HASH is None:
        return False
    return username == _admin.ADMIN_USERNAME and check_password_hash(
        _admin.ADMIN_PASSWORD_HASH, password
    )


def make_localhost_guard(allow_remote):
    """Return a before_request callable that 403s non-localhost when allow_remote is False."""

    def _guard():
        if not allow_remote and request.remote_addr not in {"127.0.0.1", "::1"}:
            abort(403)

    return _guard


def require_login():
    """before_request: redirect to login unless authenticated or on an exempt endpoint."""
    if request.endpoint in _EXEMPT_ENDPOINTS:
        return None
    if not session.get("logged_in"):
        return redirect(url_for("auth.login", next=request.path))
    return None
