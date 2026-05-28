"""App-wide authentication blueprint: login and logout."""

from __future__ import annotations

from urllib.parse import urlparse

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

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login() -> ResponseReturnValue:
    """App login page."""
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        if verify_credentials(username, password):
            session["logged_in"] = True
            next_url = request.form.get("next") or request.args.get("next") or "/"
            parsed = urlparse(next_url)
            if parsed.netloc:
                next_url = "/"
            return redirect(next_url)
        flash("Invalid username or password.", "danger")

    next_url = request.args.get("next", "")
    return render_template("login.html", next=next_url)


@auth_bp.route("/logout")
def logout() -> ResponseReturnValue:
    """App logout — clears both app and admin sessions."""
    session.pop("logged_in", None)
    session.pop("admin_logged_in", None)
    flash("Logged out successfully.", "success")
    return redirect(url_for("auth.login"))
