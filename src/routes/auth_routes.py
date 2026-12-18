"""App-wide authentication blueprint: login and logout."""

from __future__ import annotations

from flask import (
    Blueprint,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask.typing import ResponseReturnValue

from setup.auth import verify_credentials
from setup.login_security import client_key, get_login_limiter, safe_next_url

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login() -> ResponseReturnValue:
    """App login page."""
    if request.method == "POST":
        limiter = get_login_limiter()
        key = client_key()
        if limiter.is_blocked(key):
            flash("Too many failed login attempts. Try again later.", "danger")
            return render_template("login.html", next=""), 429

        username = request.form.get("username", "")
        password = request.form.get("password", "")
        if verify_credentials(username, password):
            limiter.reset(key)
            next_url = request.form.get("next") or request.args.get("next")
            # Fresh session on login: drops any pre-login (possibly planted) state.
            session.clear()
            session.permanent = True
            session["logged_in"] = True
            return redirect(safe_next_url(next_url))
        limiter.record_failure(key)
        flash("Invalid username or password.", "danger")

    next_url = safe_next_url(request.args.get("next"), default="")
    return render_template("login.html", next=next_url)


@auth_bp.route("/logout")
def logout() -> ResponseReturnValue:
    """App logout — clears both app and admin sessions."""
    session.pop("logged_in", None)
    session.pop("admin_logged_in", None)
    flash("Logged out successfully.", "success")
    return redirect(url_for("auth.login"))
