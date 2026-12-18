"""Security helpers: localhost guard and app-wide login gate."""

from __future__ import annotations

import hmac
import os
from collections.abc import Callable

import yaml
from flask import abort, redirect, request, session, url_for
from flask.typing import ResponseReturnValue
from werkzeug.security import check_password_hash

_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "../cfg/user_config.yaml")

_EXEMPT_ENDPOINTS: frozenset[str] = frozenset(
    {"auth.login", "admin.login", "health.healthz", "static", "vendor.plotly_js"}
)


def load_allow_remote() -> bool:
    """Return True if non-localhost access is explicitly permitted.

    ``FINANCE_ALLOW_REMOTE`` (env) wins over ``allow_remote`` in the YAML.
    """
    from setup.config import ENV_ALLOW_REMOTE, env_bool  # pylint: disable=C0415

    env_value = env_bool(ENV_ALLOW_REMOTE)
    if env_value is not None:
        return env_value
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as fh:
            config: dict[str, object] = yaml.safe_load(fh) or {}
        return bool(config.get("allow_remote", False))
    except FileNotFoundError:
        return False


def verify_credentials(username: str, password: str) -> bool:
    """Return True if username/password match the configured admin credentials."""
    import routes.admin_routes as _admin  # late import so monkeypatching works in tests

    admin_username, admin_password_hash = _admin.get_admin_credentials()
    if admin_username is None or admin_password_hash is None:
        return False
    # Evaluate both checks unconditionally so timing does not reveal which failed.
    username_ok = usernames_match(username, admin_username)
    password_ok = check_password_hash(admin_password_hash, password)
    return username_ok and password_ok


def usernames_match(supplied: str, expected: str) -> bool:
    """Constant-time username comparison (UTF-8 bytes, so non-ASCII is safe)."""
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def make_localhost_guard(
    allow_remote: bool,
) -> Callable[[], ResponseReturnValue | None]:
    """Return a before_request callable that 403s non-localhost
    when allow_remote is False."""

    def _guard() -> ResponseReturnValue | None:
        if not allow_remote and request.remote_addr not in {"127.0.0.1", "::1"}:
            from setup.config import forbidden_response  # pylint: disable=C0415

            abort(forbidden_response(request.remote_addr))
        return None

    return _guard


def require_login() -> ResponseReturnValue | None:
    """before_request: redirect to /login unless authenticated
    or on an exempt endpoint."""
    if request.endpoint in _EXEMPT_ENDPOINTS:
        return None
    if not session.get("logged_in"):
        return redirect(url_for("auth.login", next=request.path))
    return None
