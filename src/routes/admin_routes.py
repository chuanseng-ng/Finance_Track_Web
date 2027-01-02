"""This module contains the routes for the admin panel of the application."""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Mapping
from typing import Any

from flask import (
    Blueprint,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask.typing import ResponseReturnValue
from flask_babel import gettext, ngettext
from werkzeug.security import check_password_hash, generate_password_hash

from repository import ConversionFailed, InvalidEdit, RecordNotFound
from repository import accounts as account_repo
from repository import categories as category_repo
from repository import expenses as expense_repo
from repository import system as system_repo
from repository.common import deleted_at_iso
from setup.auth import usernames_match
from setup.config import (
    admin_env_key,
    app_env_key,
    config_file_key,
    load_yaml_config,
    resolve_admin_credentials,
    resolve_app_credentials,
    warn_plaintext_password,
)
from setup.login_security import (
    client_key,
    current_path,
    get_login_limiter,
    safe_next_url,
)
from setup.setup_stg import ISO_4217_CODES, is_supported_currency

admin_bp = Blueprint("admin", __name__)

logger = logging.getLogger(__name__)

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
    config = load_yaml_config(CONFIG_PATH)
    username, password_hash, plaintext = resolve_admin_credentials(config)
    if password_hash is None and plaintext is not None:
        warn_plaintext_password()
        password_hash = generate_password_hash(plaintext)
    result = (username, password_hash)
    _CREDENTIALS_CACHE.clear()
    _CREDENTIALS_CACHE[key] = result
    return result


_APP_CREDENTIALS_CACHE: dict[tuple[object, ...], tuple[str | None, str | None]] = {}


def get_app_credentials() -> tuple[str | None, str | None]:
    """Return (username, password_hash) of the optional everyday app user.

    Read from ``FINANCE_APP_USERNAME`` / ``FINANCE_APP_PASSWORD_HASH`` or
    ``app_username`` / ``app_password_hash`` in user_config.yaml (env wins),
    cached like the admin credentials. (None, None) when not configured.
    """
    key = (config_file_key(CONFIG_PATH), *app_env_key())
    cached = _APP_CREDENTIALS_CACHE.get(key)
    if cached is not None:
        return cached
    result = resolve_app_credentials(load_yaml_config(CONFIG_PATH))
    _APP_CREDENTIALS_CACHE.clear()
    _APP_CREDENTIALS_CACHE[key] = result
    return result


def admin_login_redirect(
    message: str, next_path: str | None = None
) -> ResponseReturnValue:
    """Send a non-admin to the admin login, which returns them to *next_path*.

    *next_path* defaults to the current page; POST-only endpoints pass the
    page their form lives on instead.
    """
    flash(message, "warning")
    return redirect(url_for("admin.login", next=next_path or current_path()))


@admin_bp.route("/login", methods=["GET", "POST"])
def login() -> ResponseReturnValue:
    """Admin login page; on success, back to the page that asked (``next``)."""
    # Only same-origin paths survive; anything else means the admin dashboard.
    next_url = safe_next_url(
        request.form.get("next") or request.args.get("next"), default=""
    )
    if request.method == "GET" and session.get("admin_logged_in"):
        return redirect(next_url or url_for("admin.dashboard"))
    if request.method == "POST":
        limiter = get_login_limiter()
        key = client_key()
        if limiter.is_blocked(key):
            flash(gettext("Too many failed login attempts. Try again later."), "danger")
            return render_template("admin_login.html", next=next_url), 429

        admin_username, admin_password_hash = get_admin_credentials()
        if admin_username is None or admin_password_hash is None:
            flash(
                gettext("Admin credentials are not configured in user_config.yaml."),
                "danger",
            )
            return render_template("admin_login.html", next=next_url), 503

        username = request.form.get("username", "")
        password = request.form.get("password", "")

        # pylint: disable=no-else-return
        username_ok = usernames_match(username, admin_username)
        password_ok = check_password_hash(admin_password_hash, password)
        if username_ok and password_ok:
            limiter.reset(key, username)
            # Fresh session on login: drops any pre-login (possibly planted) state.
            session.clear()
            session.permanent = True
            session["admin_logged_in"] = True
            session["logged_in"] = True
            return redirect(next_url or url_for("admin.dashboard"))
        else:
            limiter.record_failure(key, username)
            flash(gettext("Invalid username or password."), "danger")

    return render_template("admin_login.html", next=next_url)


@admin_bp.route("/edit_table", methods=["GET", "POST"])
def edit_table() -> ResponseReturnValue:  # pylint: disable=too-many-return-statements
    """Display and edit the SQL database as a table based on a date range."""
    if not session.get("admin_logged_in"):
        return admin_login_redirect(
            gettext("Please log in to access the admin dashboard.")
        )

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
        flash(gettext("Invalid year parameter."), "danger")
        return redirect(url_for("admin.edit_table"))
    db_year_str = str(db_year_int)

    if request.method == "POST":
        return _edit_row(db_year_int)

    try:
        # Read-only: viewing a year never creates its DB file.
        rows, columns = expense_repo.expenses_between(db_year_int, start_date, end_date)
    except sqlite3.Error as e:
        flash(
            gettext(
                "Error connecting to the database for year %(year)s: %(error)s",
                year=db_year_str,
                error=str(e),
            ),
            "danger",
        )
        return redirect(url_for("admin.edit_table"))

    return render_template(
        "edit_table.html",
        rows=rows,
        columns=columns,
        editable_columns=expense_repo.EDITABLE_COLUMNS,
        year=db_year_str,
        start_date=start_date,
        end_date=end_date,
    )


def _edit_row(year: int) -> ResponseReturnValue:
    """Apply one admin-grid edit through the shared expense edit path.

    Accepts JSON ``{"id": ..., "fields": {...}}`` (one atomic edit per row) or
    the form fields ``id`` / ``column`` / ``value``. The column whitelist,
    validation, re-conversion and year changes are those of
    :func:`repository.expenses.edit_expense` (the same as ``/expense/<id>/edit``).
    """
    payload: Any = request.get_json(silent=True)
    data: Mapping[str, Any] = payload if isinstance(payload, dict) else request.form
    try:
        record_id = int(data.get("id"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": gettext("Invalid record id.")}), 400
    try:
        fields = expense_repo.parse_edit_fields(data)
        result = expense_repo.edit_expense(year, record_id, fields)
    except InvalidEdit as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except RecordNotFound:
        return jsonify({"success": False, "error": gettext("Record not found.")}), 404
    except ConversionFailed as exc:
        return jsonify({"success": False, "error": str(exc)}), 502
    except sqlite3.Error:
        logger.exception("Database error editing expense %s", record_id)
        return jsonify(
            {"success": False, "error": gettext("An internal error occurred.")}
        )
    return jsonify(
        {"success": True, "id": result.id, "year": result.year, "moved": result.moved}
    )


@admin_bp.route("/logout")
def logout() -> ResponseReturnValue:
    """Admin logout."""
    session.pop("admin_logged_in", None)
    flash(gettext("Logged out successfully."), "success")
    return redirect(url_for("admin.login"))


@admin_bp.route("/dashboard")
def dashboard() -> ResponseReturnValue:
    """Admin dashboard."""
    if not session.get("admin_logged_in"):
        return admin_login_redirect(
            gettext("Please log in to access the admin dashboard.")
        )

    try:
        stats: system_repo.Stats | None = system_repo.stats()
    except sqlite3.DatabaseError:
        logger.exception("Could not read database figures for the admin dashboard")
        stats = None
    return render_template(
        "admin_dashboard.html",
        stats=stats,
        last_import_iso=deleted_at_iso(stats.last_import) if stats else None,
        db_size=human_size(stats.db_bytes) if stats else None,
        home_currency_open=system_repo.home_currency_open() if stats else False,
        all_currencies=sorted(ISO_4217_CODES),
    )


@admin_bp.route("/home_currency", methods=["POST"])
def set_home_currency() -> ResponseReturnValue:
    """Choose the home currency, while no amounts are saved."""
    if not session.get("admin_logged_in"):
        return admin_login_redirect(
            gettext("Please log in as admin to set the home currency.")
        )
    code = request.form.get("currency", "").strip().upper()
    if not is_supported_currency(code):
        flash(gettext("Choose a currency from the list."), "danger")
        return redirect(url_for("admin.dashboard"))
    try:
        system_repo.set_home_currency(code)
    except InvalidEdit as exc:
        flash(str(exc), "danger")
    else:
        flash(gettext("The home currency is now %(code)s.", code=code), "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/accounts", methods=["GET", "POST"])
def accounts() -> ResponseReturnValue:
    """The people with an account of their own: view and add."""
    if not session.get("admin_logged_in"):
        return admin_login_redirect(
            gettext("Please log in as admin to manage accounts.")
        )
    username = request.form.get("username", "")
    status = 200
    if request.method == "POST":
        configured = (get_admin_credentials()[0], get_app_credentials()[0])
        try:
            account = account_repo.add(
                username,
                request.form.get("password", ""),
                reserved=[name for name in configured if name],
            )
        except InvalidEdit as exc:
            flash(str(exc), "danger")
            status = 400
        else:
            flash(
                gettext("Added an account for %(name)s.", name=account.username),
                "success",
            )
            return redirect(url_for("admin.accounts"))
    return render_template(
        "admin_accounts.html",
        accounts=account_repo.list_accounts(),
        username=username,
        max_username=account_repo.MAX_USERNAME_LENGTH,
        min_password=account_repo.MIN_PASSWORD_LENGTH,
    ), status


@admin_bp.route("/accounts/<account_id>/password", methods=["POST"])
def reset_account_password(account_id: str) -> ResponseReturnValue:
    """Give an account a new password."""
    if not session.get("admin_logged_in"):
        return admin_login_redirect(
            gettext("Please log in as admin to manage accounts."),
            url_for("admin.accounts"),
        )
    try:
        account = account_repo.set_password(
            account_id, request.form.get("password", "")
        )
    except InvalidEdit as exc:
        flash(str(exc), "danger")
    except RecordNotFound:
        flash(gettext("That account no longer exists."), "warning")
    else:
        flash(gettext("%(name)s has a new password.", name=account.username), "success")
    return redirect(url_for("admin.accounts"))


@admin_bp.route("/accounts/<account_id>/active", methods=["POST"])
def set_account_active(account_id: str) -> ResponseReturnValue:
    """Turn an account on or off."""
    if not session.get("admin_logged_in"):
        return admin_login_redirect(
            gettext("Please log in as admin to manage accounts."),
            url_for("admin.accounts"),
        )
    try:
        account = account_repo.set_active(account_id, request.form.get("active") == "1")
    except RecordNotFound:
        flash(gettext("That account no longer exists."), "warning")
    else:
        flash(
            gettext("%(name)s can sign in.", name=account.username)
            if account.active
            else gettext("%(name)s can no longer sign in.", name=account.username),
            "success",
        )
    return redirect(url_for("admin.accounts"))


def human_size(n: int) -> str:
    """Return a byte count as e.g. ``812 KB`` or ``3.4 MB``."""
    if n < 1024:
        return f"{n} bytes"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


@admin_bp.route("/categories", methods=["GET", "POST"])
def categories() -> ResponseReturnValue:
    """The category list behind every category drop-down: view and add."""
    if not session.get("admin_logged_in"):
        return admin_login_redirect(
            gettext("Please log in as admin to manage categories.")
        )
    if request.method == "POST":
        try:
            name = category_repo.add(request.form.get("name", ""))
        except InvalidEdit as exc:
            flash(str(exc), "danger")
        else:
            flash(gettext("Added category '%(name)s'.", name=name), "success")
        return redirect(url_for("admin.categories"))
    return render_template(
        "admin_categories.html",
        categories=category_repo.list_with_usage(),
        max_length=category_repo.MAX_NAME_LENGTH,
    )


@admin_bp.route("/categories/<int:category_id>/rename", methods=["POST"])
def rename_category(category_id: int) -> ResponseReturnValue:
    """Rename a category (merging it into a listed one of that name) and its rows."""
    if not session.get("admin_logged_in"):
        return admin_login_redirect(
            gettext("Please log in as admin to manage categories."),
            url_for("admin.categories"),
        )
    try:
        done = category_repo.rename(category_id, request.form.get("name", ""))
    except InvalidEdit as exc:
        flash(str(exc), "danger")
    except RecordNotFound:
        flash(gettext("That category no longer exists."), "warning")
    else:
        flash(_renamed_message(done), "success")
    return redirect(url_for("admin.categories"))


def _renamed_message(done: category_repo.Renamed) -> str:
    if not done.merged:
        return ngettext(
            "Renamed to '%(name)s' (%(num)s row updated).",
            "Renamed to '%(name)s' (%(num)s rows updated).",
            done.rows,
            name=done.name,
        )
    message = ngettext(
        "Merged into '%(name)s' (%(num)s row moved).",
        "Merged into '%(name)s' (%(num)s rows moved).",
        done.rows,
        name=done.name,
    )
    if done.budgets_dropped:
        message += " " + gettext(
            "Both categories had a budget for %(years)s; "
            "'%(name)s' kept one and the other was removed.",
            years=", ".join(str(y) for y in done.budgets_dropped),
            name=done.name,
        )
    return message


@admin_bp.route("/categories/<int:category_id>/remove", methods=["POST"])
def remove_category(category_id: int) -> ResponseReturnValue:
    """Remove a category that no row uses."""
    if not session.get("admin_logged_in"):
        return admin_login_redirect(
            gettext("Please log in as admin to manage categories."),
            url_for("admin.categories"),
        )
    try:
        name = category_repo.remove(category_id)
    except InvalidEdit as exc:
        flash(str(exc), "danger")
    except RecordNotFound:
        flash(gettext("That category no longer exists."), "warning")
    else:
        flash(gettext("Removed category '%(name)s'.", name=name), "success")
    return redirect(url_for("admin.categories"))
