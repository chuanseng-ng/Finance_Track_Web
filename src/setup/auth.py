"""Security helpers: localhost guard and app-wide login gate."""

from __future__ import annotations

import hmac
import os
from collections.abc import Callable

from flask import abort, g, jsonify, redirect, request, session, url_for
from flask.typing import ResponseReturnValue
from flask_babel import lazy_gettext
from werkzeug.security import check_password_hash

from repository import accounts
from setup.login_security import current_path

_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "../cfg/user_config.yaml")

_EXEMPT_ENDPOINTS: frozenset[str] = frozenset(
    {"auth.login", "admin.login", "health.healthz", "static", "vendor.plotly_js"}
)


def load_allow_remote() -> bool:
    """Return True if non-localhost access is explicitly permitted.

    ``FINANCE_ALLOW_REMOTE`` (env) wins over ``allow_remote`` in the YAML.
    """
    from setup.config import (  # pylint: disable=C0415
        ENV_ALLOW_REMOTE,
        env_bool,
        load_yaml_config,
    )

    env_value = env_bool(ENV_ALLOW_REMOTE)
    if env_value is not None:
        return env_value
    return bool(load_yaml_config(_CONFIG_PATH).get("allow_remote", False))


def load_trusted_proxies() -> int:
    """Return how many reverse proxies in front of the app to trust (0 = none).

    ``FINANCE_TRUSTED_PROXIES`` (env) wins over ``trusted_proxies`` in the YAML.
    Read once at startup.
    """
    from setup.config import (  # pylint: disable=C0415
        ENV_TRUSTED_PROXIES,
        env_str,
        load_yaml_config,
        parse_trusted_proxies,
    )

    env_value = env_str(ENV_TRUSTED_PROXIES)
    if env_value is not None:
        return parse_trusted_proxies(env_value, ENV_TRUSTED_PROXIES)
    return parse_trusted_proxies(
        load_yaml_config(_CONFIG_PATH).get("trusted_proxies"), "trusted_proxies"
    )


def warn_on_untrusted_proxy() -> None:
    """before_request hook (no trusted proxies): flag an unexpected proxy once."""
    from setup.config import warn_untrusted_forwarded_for  # pylint: disable=C0415

    warn_untrusted_forwarded_for(
        request.remote_addr, request.headers.get("X-Forwarded-For")
    )


def verify_credentials(username: str, password: str) -> bool:
    """Return True if username/password open the app (``/login``).

    Both the admin and the optional app user (``app_username`` /
    ``app_password_hash``) may log in to the app; only the admin can open the
    admin panel, which checks the admin credentials alone.
    """
    import routes.admin_routes as _admin  # late import so monkeypatching works in tests

    accepted = False
    for expected_user, expected_hash in (
        _admin.get_admin_credentials(),
        _admin.get_app_credentials(),
    ):
        if expected_user is None or expected_hash is None:
            continue
        # Evaluate every check so timing does not reveal which one failed.
        username_ok = usernames_match(username, expected_user)
        password_ok = check_password_hash(expected_hash, password)
        accepted = (username_ok and password_ok) or accepted
    return accepted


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


SESSION_ENDED = lazy_gettext(
    "Your session ended, so nothing was saved. Reload the page to log in again."
)


def manages_data() -> bool:
    """True when this login may change the categories, home currency and imports.

    An account manages its own data; the shared data is the admin's to manage,
    not the everyday login's.
    """
    return "account_id" in session or bool(session.get("admin_logged_in"))


def wants_json() -> bool:
    """True for the pages' own fetch calls, which read a JSON reply."""
    return request.is_json or request.headers.get("X-CSRFToken") is not None


def require_login() -> ResponseReturnValue | None:
    """before_request: redirect to /login unless authenticated
    or on an exempt endpoint. An account that was turned off, or whose
    password changed since this login, is signed out here."""
    if request.endpoint in _EXEMPT_ENDPOINTS:
        return None
    if "account_id" in session:
        account = accounts.get(session["account_id"])
        if (
            account is None
            or not account.active
            or account.version != session.get("account_version")
        ):
            session.clear()
        g.account = account
    if not session.get("logged_in"):
        if wants_json():
            return jsonify({"success": False, "error": str(SESSION_ENDED)}), 401
        # Return to the same view after login; a POST-only URL can't be reopened.
        target = current_path() if request.method in ("GET", "HEAD") else "/"
        return redirect(url_for("auth.login", next=target))
    return None
