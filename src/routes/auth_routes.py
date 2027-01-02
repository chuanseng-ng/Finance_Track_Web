"""App-wide authentication blueprint: login and logout."""

from __future__ import annotations

import logging

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask.typing import ResponseReturnValue
from flask_babel import gettext, lazy_gettext
from flask_wtf.csrf import CSRFError

from repository import InvalidEdit, accounts, system
from setup.auth import SESSION_ENDED, verify_credentials, wants_json
from setup.login_security import client_key, get_login_limiter, safe_next_url
from setup.setup_stg import ISO_4217_CODES, alert_email, email_available

auth_bp = Blueprint("auth", __name__)
logger = logging.getLogger(__name__)

_SECURE_COOKIE_OVER_HTTP = lazy_gettext(
    "This app sends its login cookie only over HTTPS (FINANCE_SECURE_COOKIES "
    "is on), but this page was opened over plain http, so the browser never "
    "sent the cookie back. Open the app at its https:// address, or turn "
    "FINANCE_SECURE_COOKIES off if you use plain http."
)
_SESSION_MISSING = lazy_gettext(
    "Your session expired or your browser did not send the app's cookie. "
    "Reload the page and try again. If it keeps happening, allow cookies for "
    "this site and set a fixed FLASK_SECRET_KEY (a random one changes on "
    "every restart)."
)


@auth_bp.app_errorhandler(CSRFError)
def csrf_error(err: CSRFError) -> ResponseReturnValue:
    """Explain a rejected form instead of Flask-WTF's bare 400 page."""
    secure_mismatch = bool(
        current_app.config.get("SESSION_COOKIE_SECURE") and not request.is_secure
    )
    message = _SECURE_COOKIE_OVER_HTTP if secure_mismatch else _SESSION_MISSING
    if wants_json() and not secure_mismatch and not session.get("logged_in"):
        message = SESSION_ENDED
    logger.warning(
        "Rejected %s %s: %s%s",
        request.method,
        request.path,
        err.description,
        " (secure cookies over plain http)" if secure_mismatch else "",
    )
    if wants_json():
        return jsonify({"success": False, "error": str(message)}), 400
    return render_template("csrf_error.html", message=message), 400


@auth_bp.route("/login", methods=["GET", "POST"])
def login() -> ResponseReturnValue:
    """App login page."""
    if request.method == "POST":
        limiter = get_login_limiter()
        key = client_key()
        if limiter.is_blocked(key):
            flash(gettext("Too many failed login attempts. Try again later."), "danger")
            return render_template("login.html", next=""), 429

        username = request.form.get("username", "")
        password = request.form.get("password", "")
        account = None
        if verify_credentials(username, password) or (
            account := accounts.verify(username, password)
        ):
            limiter.reset(key, username)
            next_url = request.form.get("next") or request.args.get("next")
            # Fresh session on login: drops any pre-login (possibly planted) state.
            session.clear()
            session.permanent = True
            session["logged_in"] = True
            if account is not None:
                session["account_id"] = account.id
                session["account_version"] = account.version
            return redirect(safe_next_url(next_url))
        limiter.record_failure(key, username)
        flash(gettext("Invalid username or password."), "danger")

    next_url = safe_next_url(request.args.get("next"), default="")
    return render_template("login.html", next=next_url)


@auth_bp.route("/logout")
def logout() -> ResponseReturnValue:
    """App logout — clears both app and admin sessions."""
    session.clear()
    flash(gettext("Logged out successfully."), "success")
    return redirect(url_for("auth.login"))


@auth_bp.route("/account/settings", methods=["GET", "POST"])
def settings() -> ResponseReturnValue:
    """An account's own settings; the configured logins use the admin dashboard."""
    if g.get("account") is None:
        abort(404)
    if request.method == "POST":
        try:
            system.set_alert_email(request.form.get("email", ""))
        except InvalidEdit as exc:
            flash(str(exc), "danger")
        else:
            flash(gettext("Settings saved."), "success")
        return redirect(url_for("auth.settings"))
    return render_template(
        "account_settings.html",
        home_currency_open=system.home_currency_open(),
        all_currencies=sorted(ISO_4217_CODES),
        email_available=email_available(),
        alert_email=alert_email(),
        max_email=system.MAX_EMAIL_LENGTH,
    )


@auth_bp.route("/account/password", methods=["GET", "POST"])
def change_password() -> ResponseReturnValue:
    """Let an account change its password; the configured logins have none here."""
    account: accounts.Account | None = g.get("account")
    if account is None:
        abort(404)
    status = 200
    if request.method == "POST":
        limiter = get_login_limiter()
        key = client_key()
        password = request.form.get("password", "")
        if limiter.is_blocked(key):
            error, status = gettext("Too many failed attempts. Try again later."), 429
        elif not accounts.verify(account.username, request.form.get("current", "")):
            limiter.record_failure(key, account.username)
            error, status = gettext("The current password is wrong."), 400
        elif password != request.form.get("repeat", ""):
            error, status = gettext("The new passwords do not match."), 400
        else:
            try:
                changed = accounts.set_password(account.id, password)
            except InvalidEdit as exc:
                error, status = str(exc), 400
            else:
                limiter.reset(key, account.username)
                session["account_version"] = changed.version
                flash(gettext("Password changed."), "success")
                return redirect(url_for("index.index"))
        flash(error, "danger")
    return render_template(
        "account_password.html", min_password=accounts.MIN_PASSWORD_LENGTH
    ), status
