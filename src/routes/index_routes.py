"""This module contains the routes for the index page."""

from __future__ import annotations

import calendar
import logging
import math
import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Any

import plotly.graph_objects as go
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue

from db_import.db_import import update_database_from_excel
from routes.expense_routes import _query_filtered_expenses
from setup.money import from_cents
from setup.notify import send_budget_alert_email
from setup.setup_db import (
    get_db,
    list_known_years,
    month_filter,
    query_multi_year,
    read_db,
    validate_year,
)
from setup.setup_stg import get_budget_alert_threshold, get_smtp_config

index_bp = Blueprint("index", __name__)


@index_bp.route("/")
def index() -> ResponseReturnValue:
    """Function to render the index page"""
    try:
        current_year = datetime.now().year
        current_month = datetime.now().strftime("%m")
        last_day = calendar.monthrange(current_year, int(current_month))[1]
        month_start = f"{current_year}-{current_month}-01"
        month_end = f"{current_year}-{current_month}-{last_day:02d}"

        month_cond, month_key = month_filter(current_year, current_month)

        # Read-only: the dashboard never creates a DB file. Every month-scoped
        # query filters on year *and* month via month_filter().
        with read_db(current_year) as conn:
            cursor = conn.cursor()
            cursor.execute(
                f"SELECT SUM(price_sgd) FROM expenses WHERE {month_cond}",
                (month_key,),
            )
            month_spend: float = from_cents(cursor.fetchone()[0])

            # Per-currency totals for one-off expenses in the current month.
            cursor.execute(
                "SELECT currency, SUM(price), SUM(price_sgd) FROM expenses "
                f"WHERE {month_cond} GROUP BY currency",
                (month_key,),
            )
            expense_currency_rows: list[Any] = [
                (cur, from_cents(osum), from_cents(ssum))
                for cur, osum, ssum in cursor.fetchall()
            ]

            # Category x currency breakdown for the donut hover tooltips.
            cursor.execute(
                "SELECT category, currency, SUM(price), SUM(price_sgd) FROM expenses "
                f"WHERE {month_cond} GROUP BY category, currency",
                (month_key,),
            )
            cat_currency_rows: list[Any] = [
                (cat, cur, from_cents(osum), from_cents(ssum))
                for cat, cur, osum, ssum in cursor.fetchall()
            ]

            # Category breakdown for the donut chart
            cursor.execute(
                "SELECT category, SUM(price_sgd) FROM expenses "
                f"WHERE {month_cond} "
                "GROUP BY category ORDER BY SUM(price_sgd) DESC",
                (month_key,),
            )
            cat_rows: list[Any] = [
                (cat, from_cents(ssum)) for cat, ssum in cursor.fetchall()
            ]

            # Budget progress data
            cursor.execute("SELECT id, category, monthly_amount FROM budgets")
            budget_rows: list[Any] = [
                (bid, bcat, from_cents(bamt)) for bid, bcat, bamt in cursor.fetchall()
            ]

        # Recurring expenses and salary span year boundaries, so query across
        # all known year DBs (batched ATTACH) and aggregate the cents in Python.
        known_years = list_known_years()
        active = "WHERE start_date <= ? AND (end_date = '' OR end_date >= ?)"
        recur_rows = query_multi_year(
            known_years,
            lambda _year, schema: (
                "SELECT currency, ori_price, price_sgd "
                f"FROM {schema}.recurring_expenses {active}",
                (month_end, month_start),
            ),
        )
        month_recur_spend: float = from_cents(sum(r[2] or 0 for r in recur_rows))
        recur_by_currency: dict[str, list[int]] = {}
        for cur, ori, sgd in recur_rows:
            acc = recur_by_currency.setdefault(cur, [0, 0])
            acc[0] += ori or 0
            acc[1] += sgd or 0
        recur_currency_rows: list[Any] = [
            (cur, from_cents(osum), from_cents(ssum))
            for cur, (osum, ssum) in recur_by_currency.items()
        ]

        salary_rows = query_multi_year(
            known_years,
            lambda _year, schema: (
                f"SELECT amount FROM {schema}.salary {active}",
                (month_end, month_start),
            ),
        )
        month_salary: float = from_cents(sum(r[0] or 0 for r in salary_rows))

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
            category_chart_html = fig.to_html(full_html=False, include_plotlyjs="cdn")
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
        logging.error("Exception occurred", exc_info=True)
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
        new_alerts: list[dict[str, Any]] = []
        with closing(get_db(year)) as conn:
            cursor = conn.cursor()
            for alert in alerts:
                cursor.execute(
                    "INSERT OR IGNORE INTO budget_alert_log "
                    "(category, period, threshold, sent_at) VALUES (?, ?, ?, ?)",
                    (alert["category"], period, threshold, sent_at),
                )
                if cursor.rowcount == 1:
                    new_alerts.append(alert)
            conn.commit()
            if not new_alerts:
                return
            if not send_budget_alert_email(new_alerts):
                # Email failed to send: roll back the log rows so the next
                # dashboard load can retry instead of silently dropping alerts.
                cursor.executemany(
                    "DELETE FROM budget_alert_log WHERE category = ? AND period = ?",
                    [(a["category"], period) for a in new_alerts],
                )
                conn.commit()
    except sqlite3.DatabaseError:
        logging.error("Failed to record/send budget alerts", exc_info=True)


@index_bp.route("/upload_excel", methods=["GET", "POST"])
def upload_excel() -> ResponseReturnValue:
    """Render the page to input the Excel file path and handle the upload."""
    if request.method == "POST":
        excel_path = request.form.get("excel_path")
        year = request.form.get("year")

        if not excel_path or not year:
            flash("Please provide both the Excel file path and the year.", "warning")
            return redirect(url_for("index.upload_excel"))

        try:
            year_int = int(year)
            if year_int < 1000 or year_int > 9999:
                raise ValueError
        except (TypeError, ValueError):
            flash("Please provide a valid 4-digit year.", "warning")
            return redirect(url_for("index.upload_excel"))

        try:
            update_database_from_excel(excel_path, year_int)
        except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
            logging.error("Exception occurred", exc_info=True)
            return jsonify({"error": "An internal error has occurred!"}), 500

        return redirect(url_for("index.index"))

    return render_template("upload_excel.html")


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
        rows, columns = _query_filtered_expenses(
            year_int,
            month=month or None,
            category=category or None,
            q=q or None,
        )

        with read_db(year_int) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT DISTINCT category FROM expenses "
                "WHERE strftime('%Y', date) = ? ORDER BY category",
                (str(year_int),),
            )
            categories = [r[0] for r in cursor.fetchall()]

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
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500
