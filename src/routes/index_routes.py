"""This module contains the routes for the index page."""

from __future__ import annotations

import calendar
import io
import logging
import math
import sqlite3
import zipfile
from datetime import datetime
from typing import Any

import plotly.graph_objects as go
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

from db_import.db_import import update_database_from_excel
from repository import budgets as budget_repo
from repository import expenses as expense_repo
from repository import recurring as recurring_repo
from repository import salary as salary_repo
from routes.trash_routes import purge_expired_quietly
from setup.charts import figure_html
from setup.notify import send_budget_alert_email
from setup.setup_db import month_filter, validate_year
from setup.setup_stg import get_budget_alert_threshold, get_smtp_config

index_bp = Blueprint("index", __name__)

logger = logging.getLogger(__name__)


@index_bp.route("/")
def index() -> ResponseReturnValue:
    """Function to render the index page"""
    # Permanently remove rows soft-deleted more than RETENTION_DAYS ago (cheap
    # read-only probe when nothing is due; failures are logged, not raised).
    purge_expired_quietly()
    try:
        current_year = datetime.now().year
        current_month = datetime.now().strftime("%m")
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
        budget_rows: list[Any] = budget_repo.list_budgets(current_year, ordered=False)

        # Recurring expenses and salary span year boundaries: they are matched
        # on their active date range, not on a year.
        recurring = recurring_repo.active_totals(month_start, month_end)
        month_recur_spend: float = recurring.total_sgd
        recur_currency_rows: list[Any] = recurring.by_currency
        month_salary: float = salary_repo.active_total(month_start, month_end)

        total_month_spend = month_spend + month_recur_spend
        total_month_balance = month_salary - total_month_spend

        # Combine one-off + recurring per-currency totals into a single breakdown.
        currency_totals: dict[str, dict[str, float]] = {}
        for cur_rows in (expense_currency_rows, recur_currency_rows):
            for cur_code, ori_sum, sgd_sum in cur_rows:
                if not cur_code:
                    continue
                bucket = currency_totals.setdefault(
                    cur_code, {"original_total": 0.0, "sgd_total": 0.0}
                )
                bucket["original_total"] += ori_sum or 0
                bucket["sgd_total"] += sgd_sum or 0
        currency_breakdown: list[dict[str, Any]] = [
            {
                "currency": code,
                "original_total": totals["original_total"],
                "sgd_total": totals["sgd_total"],
            }
            for code, totals in sorted(
                currency_totals.items(), key=lambda kv: -kv[1]["sgd_total"]
            )
        ]
        # Hide the breakdown when only SGD is in play — otherwise it's noise.
        if len(currency_breakdown) <= 1 and all(
            c["currency"] == "SGD" for c in currency_breakdown
        ):
            currency_breakdown = []

        # Build category breakdown chart HTML
        category_chart_html: str | None
        if cat_rows:
            labels = [r[0] for r in cat_rows]
            values = [r[1] for r in cat_rows]
            # Pre-format per-category currency contributions for the hover tooltip.
            per_cat: dict[str, list[str]] = {label: [] for label in labels}
            for cat, cur_code, ori_sum, sgd_sum in cat_currency_rows:
                if cat not in per_cat or not cur_code:
                    continue
                per_cat[cat].append(
                    f"{cur_code} {ori_sum or 0:.2f} → SGD {sgd_sum or 0:.2f}"
                )
            customdata = ["<br>".join(per_cat[label]) or "—" for label in labels]
            fig = go.Figure(
                go.Pie(
                    labels=labels,
                    values=values,
                    hole=0.4,
                    customdata=customdata,
                    hovertemplate=(
                        "<b>%{label}</b><br>SGD %{value:.2f}"
                        "<br>%{customdata}<extra></extra>"
                    ),
                )
            )
            fig.update_layout(
                title="This Month's Spending by Category",
                margin=dict(t=40, b=0, l=0, r=0),
                template="plotly_white",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                height=300,
            )
            category_chart_html = figure_html(fig)
        else:
            category_chart_html = None

        # Build budget progress entries
        cat_spend_map: dict[str, float] = {r[0]: r[1] for r in cat_rows}
        alert_threshold = get_budget_alert_threshold()
        budget_progress: list[dict[str, Any]] = []
        budget_alerts: list[dict[str, Any]] = []
        for _, bcat, bamt in budget_rows:
            spent = cat_spend_map.get(bcat, 0) or 0
            raw_pct = round(spent / bamt * 100, 1) if bamt else 0
            pct = min(raw_pct, 100)
            color = (
                "bg-success"
                if pct < 60
                else ("bg-warning" if pct < 90 else "bg-danger")
            )
            budget_progress.append(
                {
                    "category": bcat,
                    "budget": bamt,
                    "spent": spent,
                    "pct": pct,
                    "color": color,
                }
            )
            if bamt and raw_pct >= alert_threshold:
                budget_alerts.append(
                    {
                        "category": bcat,
                        "budget": bamt,
                        "spent": spent,
                        "pct": raw_pct,
                    }
                )

        # Email any newly-crossed alerts once per category per month (deduped via
        # budget_alert_log). Best-effort: failures must not break the dashboard.
        _send_budget_alert_emails(
            budget_alerts, current_year, current_month, alert_threshold
        )

        return render_template(
            "index.html",
            monthly_spending=total_month_spend,
            monthly_balance=total_month_balance,
            datetime=datetime,
            category_chart_html=category_chart_html,
            budget_progress=budget_progress,
            budget_alerts=budget_alerts,
            budget_alert_threshold=alert_threshold,
            currency_breakdown=currency_breakdown,
        )

    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500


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
    if not alerts or get_smtp_config() is None:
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
        return f"Request too large (limit {limit // (1024 * 1024)} MB).", 413
    return (
        render_template(
            "upload_excel.html", max_mb=limit // (1024 * 1024), too_large=True
        ),
        413,
    )


@index_bp.route("/upload_excel", methods=["GET", "POST"])
def upload_excel() -> ResponseReturnValue:
    """Upload an .xlsx workbook (admin only) and import it into the DB."""
    if not session.get("admin_logged_in"):
        flash("Please log in as admin to import Excel data.", "warning")
        return redirect(url_for("admin.login"))

    max_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
    if request.method == "POST":
        upload = request.files.get("excel_file")
        year = request.form.get("year")

        if upload is None or not upload.filename or not year:
            flash("Please choose an .xlsx file and provide the year.", "warning")
            return redirect(url_for("index.upload_excel"))

        if not upload.filename.lower().endswith(".xlsx"):
            flash("Only .xlsx files are supported.", "warning")
            return redirect(url_for("index.upload_excel"))

        try:
            year_int = int(year)
            if year_int < 1000 or year_int > 9999:
                raise ValueError
        except (TypeError, ValueError):
            flash("Please provide a valid 4-digit year.", "warning")
            return redirect(url_for("index.upload_excel"))

        # Parse from memory only; the uploaded bytes never touch a server path.
        content = upload.read(MAX_UPLOAD_BYTES + 1)
        if len(content) > MAX_UPLOAD_BYTES:
            return (
                render_template("upload_excel.html", max_mb=max_mb, too_large=True),
                413,
            )
        if not content.startswith(_XLSX_MAGIC):
            flash("The uploaded file is not a valid .xlsx workbook.", "warning")
            return redirect(url_for("index.upload_excel"))

        try:
            # Rows carry their own dates; the year is only validated.
            update_database_from_excel(io.BytesIO(content))
        except (
            KeyError,
            ValueError,
            TypeError,
            IndexError,
            zipfile.BadZipFile,
            sqlite3.DatabaseError,
        ):
            logger.exception("Excel import failed")
            flash(
                "Import failed: the workbook could not be read. No rows were imported.",
                "danger",
            )
            return redirect(url_for("index.upload_excel"))

        return redirect(url_for("index.index"))

    return render_template("upload_excel.html", max_mb=max_mb)


@index_bp.route("/expenses")
def expenses_list() -> ResponseReturnValue:
    """Paginated, filtered expense list view."""
    year_str = request.args.get("year", str(datetime.now().year))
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
        flash("Invalid year or month.", "danger")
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
            categories=categories,
        )
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500
