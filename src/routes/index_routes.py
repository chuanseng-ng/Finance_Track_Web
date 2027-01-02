"""This module contains the routes for the index page."""

from __future__ import annotations

import calendar
import io
import logging
import math
import re
import secrets
import sqlite3
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import plotly.graph_objects as go
from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask.typing import ResponseReturnValue
from flask_babel import gettext, ngettext

from db_import.db_import import (
    BlankPrice,
    BlankPriceError,
    find_blank_prices,
    update_database_from_excel,
)
from repository import budgets as budget_repo
from repository import expenses as expense_repo
from repository import recurring as recurring_repo
from repository import salary as salary_repo
from repository import system as system_repo
from routes.admin_routes import admin_login_redirect
from routes.budget_routes import carry_over_budgets
from routes.errors import error_page
from routes.trash_routes import purge_expired_quietly
from setup import clock
from setup.charts import (
    PIE_CAPTION,
    PIE_LAYOUT,
    category_colours,
    category_pie,
    figure_html,
)
from setup.home_currency import home_currency
from setup.i18n import month_year
from setup.money import to_cents
from setup.notify import send_budget_alert_email
from setup.setup_db import db_path, month_filter, validate_year
from setup.setup_stg import get_budget_alert_threshold, get_smtp_config

index_bp = Blueprint("index", __name__)

logger = logging.getLogger(__name__)


@index_bp.route("/")
def index() -> ResponseReturnValue:
    """Function to render the index page"""
    # Permanently remove rows soft-deleted more than RETENTION_DAYS ago (cheap
    # read-only probe when nothing is due; failures are logged, not raised).
    purge_expired_quietly()
    today = clock.now()
    viewed = _parse_month(request.args.get("month"), today)
    if viewed is None:
        flash(gettext("Invalid month; showing this month."), "warning")
        return redirect(url_for("index.index"))
    try:
        current_year = viewed.year
        current_month = f"{viewed.month:02d}"
        is_this_month = (viewed.year, viewed.month) == (today.year, today.month)
        last_day = calendar.monthrange(current_year, int(current_month))[1]
        month_start = f"{current_year}-{current_month}-01"
        month_end = f"{current_year}-{current_month}-{last_day:02d}"

        # Read-only: the dashboard never creates a DB file. Month-scoped
        # aggregates filter on year *and* month.
        summary = expense_repo.month_summary(current_year, current_month)
        month_spend: float = summary.total_sgd
        expense_currency_rows: list[Any] = summary.by_currency
        cat_currency_rows: list[Any] = summary.by_category_currency
        cat_rows: list[Any] = summary.by_category
        if current_year == today.year:
            carry_over_budgets(current_year)
        budget_rows: list[Any] = budget_repo.list_budgets(current_year, ordered=False)

        # Recurring expenses and salary span year boundaries: they are matched
        # on their active date range, not on a year.
        recurring = recurring_repo.month_totals(current_year, viewed.month)
        month_recur_spend: float = recurring.total_sgd
        recur_currency_rows: list[Any] = recurring.by_currency
        month_salary: float = salary_repo.active_total(month_start, month_end)

        total_month_spend = month_spend + month_recur_spend
        total_month_balance = month_salary - total_month_spend

        # The spending total split into everyday and recurring, each with its
        # foreign-currency amounts (a home-currency amount needs no "SGD x -> SGD x").
        # Kept apart because a recurring row's amounts are this month's share.
        home = home_currency()
        spending_breakdown = [
            {
                "label": label,
                "sgd_total": total,
                "foreign": [
                    {"currency": cur, "original": ori or 0, "sgd": sgd or 0}
                    for cur, ori, sgd in sorted(cur_rows, key=lambda r: -(r[2] or 0))
                    if cur and cur != home
                ],
            }
            for label, total, cur_rows in (
                (gettext("Everyday expenses"), month_spend, expense_currency_rows),
                (
                    gettext("Recurring (this month)"),
                    month_recur_spend,
                    recur_currency_rows,
                ),
            )
            if total or cur_rows
        ]
        # Hide it when it would only repeat the total.
        if len(spending_breakdown) <= 1 and not any(
            g["foreign"] for g in spending_breakdown
        ):
            spending_breakdown = []

        # Category donut: everyday expenses plus this month's recurring share,
        # so its slices add up to the spending total.
        category_chart_html: str | None
        if cat_rows or recurring.by_category:
            # Per-category foreign-currency contributions for the hover tooltip.
            per_cat: dict[str, list[str]] = {}
            for cat, cur_code, ori_sum, sgd_sum in cat_currency_rows:
                if cur_code and cur_code != home:
                    per_cat.setdefault(cat, []).append(
                        f"{cur_code} {ori_sum or 0:.2f} → {home} {sgd_sum or 0:.2f}"
                    )
            fig = go.Figure(
                category_pie(
                    cat_rows,
                    recurring.by_category,
                    {cat: "<br>".join(lines) for cat, lines in per_cat.items()},
                )
            )
            fig.update_layout(
                PIE_LAYOUT,
                margin=dict(t=8, b=8, l=8, r=8),
                template="plotly_white",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                height=260,
            )
            # The list beside the donut names every slice, so the slices
            # carry only their share.
            fig.update_traces(textinfo="percent")
            category_chart_html = figure_html(
                fig, modebar=False, alt=gettext("Donut chart of spending by category.")
            )
        else:
            category_chart_html = None

        # Totals per category (everyday + this month's recurring share) for the
        # list beside the donut, in the donut's colours.
        cat_totals: dict[str, float] = {}
        for cat, amount in [*cat_rows, *recurring.by_category]:
            cat_totals[cat] = cat_totals.get(cat, 0) + (amount or 0)
        colours = category_colours(cat_rows, recurring.by_category)
        category_totals = [
            {"category": cat, "total": total, "colour": colours[cat]}
            for cat, total in sorted(cat_totals.items(), key=lambda kv: -kv[1])
        ]

        # Budgets count recurring costs too. The label shows the real percentage
        # (e.g. 103.7%);
        # only the bar's width is capped at 100% (dashboard.js clamps data-pct).
        alert_threshold = get_budget_alert_threshold()
        budget_progress = budget_repo.progress(budget_rows, cat_totals)
        budget_alerts: list[dict[str, Any]] = [
            {k: b[k] for k in ("category", "budget", "spent", "pct")}
            for b in budget_progress
            if b["budget"] and b["pct"] >= alert_threshold
        ]

        # Email any newly-crossed alerts once per category per month (deduped via
        # budget_alert_log). Best-effort: failures must not break the dashboard.
        # Only for this month: looking back at an old month sends nothing.
        if is_this_month:
            _send_budget_alert_emails(
                budget_alerts, current_year, current_month, alert_threshold
            )

        # The month's latest expenses (newest first) for the Recent card.
        recent_rows, _ = expense_repo.filtered_expenses(
            current_year, month=current_month
        )
        prev_month = (viewed.replace(day=1) - timedelta(days=1)).replace(day=1)
        next_month = (viewed.replace(day=28) + timedelta(days=4)).replace(day=1)

        return render_template(
            "index.html",
            monthly_spending=total_month_spend,
            monthly_balance=total_month_balance,
            monthly_income=month_salary,
            datetime=datetime,
            category_chart_html=category_chart_html,
            budget_progress=budget_progress,
            budget_alerts=budget_alerts,
            budget_alert_threshold=alert_threshold,
            spending_breakdown=spending_breakdown,
            category_totals=category_totals,
            pie_caption=PIE_CAPTION if recurring.by_category else None,
            recent_expenses=recent_rows[:RECENT_COUNT],
            recent_total=len(recent_rows),
            home_currency_open=system_repo.home_currency_open(),
            viewed_month=viewed,
            month_label=month_year(viewed),
            is_this_month=is_this_month,
            prev_month=_month_key(prev_month) if _month_ok(prev_month) else None,
            next_month=None if is_this_month else _month_key(next_month),
        )

    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return error_page(500)


# Expenses listed on the dashboard's Recent card.
RECENT_COUNT = 8


def _parse_month(value: str | None, today: datetime) -> datetime | None:
    """The first day of ``?month=YYYY-MM`` (default: this month).

    None for a malformed month, one before ``MIN_YEAR`` or one after this
    month (there is nothing to show yet).
    """
    if not value:
        return today.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    try:
        month = datetime.strptime(value, "%Y-%m")
    except ValueError:
        return None
    if not _month_ok(month) or (month.year, month.month) > (today.year, today.month):
        return None
    return month


def _month_ok(month: datetime) -> bool:
    try:
        validate_year(month.year)
    except ValueError:
        return False
    return True


def _month_key(month: datetime) -> str:
    return f"{month.year}-{month.month:02d}"


def _send_budget_alert_emails(
    alerts: list[dict[str, Any]],
    year: int,
    month: str,
    threshold: float,
) -> None:
    """Email budget alerts not yet sent this month, deduped via budget_alert_log.

    Best-effort and self-contained: any failure is logged and swallowed so the
    dashboard still renders. No-op when email is unconfigured or there is nothing
    new to report.
    """
    # The one configured address is the admin's: an account's spending must not
    # be mailed there.
    if not alerts or "account_id" in session or get_smtp_config() is None:
        return

    period = f"{year}-{month}"
    sent_at = datetime.now().isoformat(timespec="seconds")
    try:
        new_categories = set(
            budget_repo.record_alerts(
                period, threshold, sent_at, [a["category"] for a in alerts]
            )
        )
        new_alerts = [a for a in alerts if a["category"] in new_categories]
        if not new_alerts:
            return
        if not send_budget_alert_email(new_alerts):
            # Email failed to send: roll back the log rows so the next
            # dashboard load can retry instead of silently dropping alerts.
            budget_repo.forget_alerts(period, [a["category"] for a in new_alerts])
    except sqlite3.DatabaseError:
        logger.exception("Failed to record/send budget alerts")


# Upper bound for an uploaded workbook; also enforced app-wide via
# MAX_CONTENT_LENGTH so oversized bodies are rejected before parsing.
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
_XLSX_MAGIC = b"PK\x03\x04"


@index_bp.app_errorhandler(413)
def request_too_large(_err: Exception) -> ResponseReturnValue:
    """Friendly response when an upload exceeds MAX_CONTENT_LENGTH."""
    limit = current_app.config.get("MAX_CONTENT_LENGTH") or MAX_UPLOAD_BYTES
    if request.endpoint != "index.upload_excel":
        return gettext(
            "Request too large (limit %(size)s MB).", size=limit // (1024 * 1024)
        ), 413
    return (
        render_template(
            "upload_excel.html", max_mb=limit // (1024 * 1024), too_large=True
        ),
        413,
    )


# Import failures reported as "could not be read" (logged, nothing imported).
_IMPORT_ERRORS = (
    KeyError,
    ValueError,
    TypeError,
    IndexError,
    zipfile.BadZipFile,
    sqlite3.DatabaseError,
)
# An upload waiting for missing prices is kept this long, then discarded.
_PENDING_KEY = "pending_import"
_PENDING_MAX_AGE = 60 * 60
_TOKEN_RE = re.compile(r"[0-9a-f]{32}")


def _pending_dir() -> Path:
    path = db_path().parent / "pending_uploads"
    path.mkdir(exist_ok=True)
    return path


def _pending_path(token: object) -> Path | None:
    """The stored upload for *token*, or None if it is invalid or gone."""
    if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token):
        return None
    path = _pending_dir() / f"{token}.xlsx"
    return path if path.is_file() else None


def _discard_pending() -> None:
    path = _pending_path(session.pop(_PENDING_KEY, None))
    if path is not None:
        path.unlink(missing_ok=True)


def _save_pending(content: bytes) -> str:
    """Store an upload until its missing prices are filled in; return a token."""
    _discard_pending()
    cutoff = time.time() - _PENDING_MAX_AGE
    for old in _pending_dir().glob("*.xlsx"):
        if old.stat().st_mtime < cutoff:
            old.unlink(missing_ok=True)
    token = secrets.token_hex(16)
    (_pending_dir() / f"{token}.xlsx").write_bytes(content)
    return token


def _entered_prices(
    rows: list[BlankPrice],
) -> tuple[dict[tuple[str, int], str], dict[int, str], list[str]]:
    """Read the price typed for each row: (overrides, errors by row, values)."""
    overrides: dict[tuple[str, int], str] = {}
    errors: dict[int, str] = {}
    values: list[str] = []
    for index, row in enumerate(rows):
        value = request.form.get(f"price_{index}", "").strip()
        values.append(value)
        try:
            if to_cents(value) < 0:
                errors[index] = gettext("Enter the amount as a positive number.")
                continue
        except ValueError:
            errors[index] = gettext("Enter a price, e.g. 12.50.")
            continue
        overrides[(row.sheet, row.row)] = value
    return overrides, errors, values


def _import_summary(added: int) -> str:
    if not added:
        return gettext(
            "Workbook read: every row was already here, so nothing was added."
        )
    return ngettext(
        "Workbook imported: %(num)s new entry.",
        "Workbook imported: %(num)s new entries.",
        added,
    )


@index_bp.route("/upload_excel", methods=["GET", "POST"])
def upload_excel() -> ResponseReturnValue:
    """Upload an .xlsx workbook (admin only) and import it into the DB."""
    if not session.get("admin_logged_in"):
        return admin_login_redirect(
            gettext("Please log in as admin to import Excel data."),
            url_for("index.upload_excel"),
        )

    max_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
    if request.method == "POST":
        # A legacy ``year`` form field (the pre-single-DB form asked for one)
        # is accepted and ignored: rows carry their own dates.
        upload = request.files.get("excel_file")

        if upload is None or not upload.filename:
            flash(gettext("Please choose an .xlsx file."), "warning")
            return redirect(url_for("index.upload_excel"))

        if not upload.filename.lower().endswith(".xlsx"):
            flash(gettext("Only .xlsx files are supported."), "warning")
            return redirect(url_for("index.upload_excel"))

        # Parse from memory only; the uploaded bytes never touch a server path.
        content = upload.read(MAX_UPLOAD_BYTES + 1)
        if len(content) > MAX_UPLOAD_BYTES:
            return (
                render_template("upload_excel.html", max_mb=max_mb, too_large=True),
                413,
            )
        if not content.startswith(_XLSX_MAGIC):
            flash(
                gettext("The uploaded file is not a valid .xlsx workbook."), "warning"
            )
            return redirect(url_for("index.upload_excel"))

        try:
            added = update_database_from_excel(io.BytesIO(content))
        except BlankPriceError as exc:
            # Nothing is imported yet: keep the workbook and ask for the prices.
            session[_PENDING_KEY] = _save_pending(content)
            return render_template("upload_fix.html", rows=exc.rows)
        except _IMPORT_ERRORS:
            logger.exception("Excel import failed")
            flash(
                gettext(
                    "Import failed: the workbook could not be read. "
                    "No rows were imported."
                ),
                "danger",
            )
            return redirect(url_for("index.upload_excel"))

        flash(_import_summary(added), "success")
        return redirect(url_for("index.index"))

    return render_template("upload_excel.html", max_mb=max_mb)


@index_bp.route("/upload_excel/fix", methods=["POST"])
def upload_excel_fix() -> ResponseReturnValue:
    """Import a held upload with the prices the user typed for its blank rows."""
    if not session.get("admin_logged_in"):
        # POST-only: come back to the upload page (the held file is gone,
        # as logging in starts a fresh session).
        return admin_login_redirect(
            gettext("Please log in as admin to import Excel data."),
            url_for("index.upload_excel"),
        )
    path = _pending_path(session.get(_PENDING_KEY))
    if path is None:
        flash(
            gettext("That upload has expired. Please upload the workbook again."),
            "warning",
        )
        return redirect(url_for("index.upload_excel"))

    content = path.read_bytes()
    try:
        # Re-read from the stored file: the form only supplies the prices.
        rows = find_blank_prices(io.BytesIO(content))
        overrides, errors, values = _entered_prices(rows)
        if errors:
            return (
                render_template(
                    "upload_fix.html", rows=rows, values=values, errors=errors
                ),
                400,
            )
        added = update_database_from_excel(io.BytesIO(content), overrides)
    except _IMPORT_ERRORS:
        logger.exception("Excel import failed")
        _discard_pending()
        flash(
            gettext(
                "Import failed: the workbook could not be read. No rows were imported."
            ),
            "danger",
        )
        return redirect(url_for("index.upload_excel"))

    _discard_pending()
    flash(
        _import_summary(added)
        + " "
        + ngettext(
            "Used the %(num)s price you entered.",
            "Used the %(num)s prices you entered.",
            len(overrides),
        ),
        "success",
    )
    return redirect(url_for("index.upload_excel"))


@index_bp.route("/upload_excel/cancel", methods=["POST"])
def upload_excel_cancel() -> ResponseReturnValue:
    """Drop a held upload without importing anything."""
    if not session.get("admin_logged_in"):
        # POST-only: come back to the upload page (the held file is gone,
        # as logging in starts a fresh session).
        return admin_login_redirect(
            gettext("Please log in as admin to import Excel data."),
            url_for("index.upload_excel"),
        )
    _discard_pending()
    flash(gettext("Import cancelled. Nothing was imported."), "info")
    return redirect(url_for("index.upload_excel"))


@index_bp.route("/expenses")
def expenses_list() -> ResponseReturnValue:
    """Paginated, filtered expense list view."""
    year_str = request.args.get("year", str(clock.now().year))
    month = request.args.get("month", "")
    category = request.args.get("category", "")
    q = request.args.get("q", "")
    try:
        page = max(1, int(request.args.get("page", 1) or 1))
    except (TypeError, ValueError):
        page = 1

    try:
        year_int = validate_year(year_str)
        if month:
            month_filter(year_int, month)  # validates 1-12
    except (TypeError, ValueError):
        flash(gettext("Invalid year or month."), "danger")
        return redirect(url_for("index.expenses_list"))

    per_page = 20

    try:
        rows, columns = expense_repo.filtered_expenses(
            year_int,
            month=month or None,
            category=category or None,
            q=q or None,
        )
        categories = expense_repo.categories(year_int)

        total = len(rows)
        # Sum of the whole filtered list (every page), for the summary line.
        total_sgd = sum(row[7] or 0 for row in rows)
        total_pages = max(1, math.ceil(total / per_page))
        page = min(page, total_pages)
        offset = (page - 1) * per_page
        page_rows = rows[offset : offset + per_page]

        return render_template(
            "expenses_list.html",
            rows=page_rows,
            columns=columns,
            year=year_int,
            month=month,
            category=category,
            q=q,
            page=page,
            total_pages=total_pages,
            total=total,
            total_sgd=total_sgd,
            categories=categories,
        )
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return error_page(500)
