"""This module contains the routes for the admin panel of the application."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from typing import Any

import yaml
from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask.typing import ResponseReturnValue
from werkzeug.security import check_password_hash, generate_password_hash

from setup.auth import usernames_match
from setup.config import (
    admin_env_key,
    config_file_key,
    resolve_admin_credentials,
    warn_plaintext_password,
)
from setup.login_security import client_key, get_login_limiter
from setup.money import rows_money_to_dollars
from setup.setup_db import get_db

admin_bp = Blueprint("admin", __name__)

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "../cfg/user_config.yaml")


# Last resolved credentials, keyed on the config file's (mtime, size) and the
# admin env vars, so a plaintext password is hashed once rather than on every
# request while edits to user_config.yaml still take effect without a restart.
_CREDENTIALS_CACHE: dict[tuple[object, ...], tuple[str | None, str | None]] = {}


def get_admin_credentials() -> tuple[str | None, str | None]:
    """Return (username, password_hash) from env vars or user_config.yaml.

    Env vars (``FINANCE_ADMIN_USERNAME``, ``FINANCE_ADMIN_PASSWORD_HASH``,
    ``FINANCE_ADMIN_PASSWORD``) win over the YAML. A stored hash
    (``admin_password_hash``) is used as-is; a plaintext ``admin_password`` is
    hashed once per config change and logs a deprecation warning.

    Returns (None, None) when the config file is absent or credentials are unset.
    """
    key = (config_file_key(CONFIG_PATH), *admin_env_key())
    cached = _CREDENTIALS_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            config: dict[str, Any] = yaml.safe_load(fh) or {}
    except FileNotFoundError:
        config = {}
    username, password_hash, plaintext = resolve_admin_credentials(config)
    if password_hash is None and plaintext is not None:
        warn_plaintext_password()
        password_hash = generate_password_hash(plaintext)
    result = (username, password_hash)
    _CREDENTIALS_CACHE.clear()
    _CREDENTIALS_CACHE[key] = result
    return result


@admin_bp.route("/login", methods=["GET", "POST"])
def login() -> ResponseReturnValue:
    """Admin login page."""
    if request.method == "POST":
        limiter = get_login_limiter()
        key = client_key()
        if limiter.is_blocked(key):
            flash("Too many failed login attempts. Try again later.", "danger")
            return render_template("admin_login.html"), 429

        admin_username, admin_password_hash = get_admin_credentials()
        if admin_username is None or admin_password_hash is None:
            flash("Admin credentials are not configured in user_config.yaml.", "danger")
            return render_template("admin_login.html"), 503

        username = request.form.get("username", "")
        password = request.form.get("password", "")

        # pylint: disable=no-else-return
        username_ok = usernames_match(username, admin_username)
        password_ok = check_password_hash(admin_password_hash, password)
        if username_ok and password_ok:
            limiter.reset(key)
            # Fresh session on login: drops any pre-login (possibly planted) state.
            session.clear()
            session.permanent = True
            session["admin_logged_in"] = True
            session["logged_in"] = True
            flash("Login successful!", "success")
            return redirect(url_for("admin.dashboard"))
        else:
            limiter.record_failure(key)
            flash("Invalid username or password.", "danger")

    return render_template("admin_login.html")


@admin_bp.route("/edit_table", methods=["GET", "POST"])
def edit_table() -> ResponseReturnValue:  # pylint: disable=too-many-return-statements
    """Display and edit the SQL database as a table based on a date range."""
    if not session.get("admin_logged_in"):
        flash("Please log in to access the admin dashboard.", "warning")
        return redirect(url_for("admin.login"))

    db_year = request.args.get("year")
    start_date = request.args.get("start_date")
    end_date = request.args.get("end_date")

    if not db_year or not start_date or not end_date:
        return render_template("select_date_range.html")

    try:
        db_year_int = int(db_year)
        if db_year_int < 1000 or db_year_int > 9999:
            raise ValueError
    except (TypeError, ValueError):
        flash("Invalid year parameter.", "danger")
        return redirect(url_for("admin.edit_table"))
    db_year_str = str(db_year_int)

    try:
        with closing(get_db(db_year_int)) as conn:
            cursor = conn.cursor()

            if request.method == "POST":
                record_id = request.form.get("id")
                column = request.form.get("column")
                value = request.form.get("value")

                allowed_expenses_columns: dict[str, str] = {
                    "id": "id",
                    "date": "date",
                    "category": "category",
                    "item": "item",
                    "location": "location",
                }
                if column not in allowed_expenses_columns:
                    return (
                        jsonify({"success": False, "error": "Invalid column name."}),
                        400,
                    )

                try:
                    col_name = allowed_expenses_columns[column]
                    sql_query = f"UPDATE expenses SET {col_name} = ? WHERE id = ?"
                    cursor.execute(sql_query, (value, record_id))
                    conn.commit()
                    return jsonify({"success": True})
                except sqlite3.Error as e:
                    current_app.logger.error(f"Database error: {str(e)}")
                    return jsonify(
                        {"success": False, "error": "An internal error occurred."}
                    )

            cursor.execute(
                "SELECT * FROM expenses WHERE date BETWEEN ? AND ?",
                (start_date, end_date),
            )
            assert cursor.description is not None
            columns = [description[0] for description in cursor.description]
            # Money columns are stored as cents; show dollars in the admin grid.
            rows = rows_money_to_dollars(cursor.fetchall(), columns)

            return render_template(
                "edit_table.html",
                rows=rows,
                columns=columns,
                year=db_year_str,
                start_date=start_date,
                end_date=end_date,
            )

    except sqlite3.Error as e:
        flash(
            f"Error connecting to the database for year {db_year_str}: {str(e)}",
            "danger",
        )
        return redirect(url_for("admin.edit_table"))


@admin_bp.route("/logout")
def logout() -> ResponseReturnValue:
    """Admin logout."""
    session.pop("admin_logged_in", None)
    flash("Logged out successfully.", "success")
    return redirect(url_for("admin.login"))


@admin_bp.route("/dashboard")
def dashboard() -> ResponseReturnValue:
    """Admin dashboard."""
    if not session.get("admin_logged_in"):
        flash("Please log in to access the admin dashboard.", "warning")
        return redirect(url_for("admin.login"))

    return render_template("admin_dashboard.html")
