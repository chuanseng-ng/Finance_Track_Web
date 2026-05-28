"""This module contains the routes for the index page."""

from __future__ import annotations

import calendar
import logging
import math
import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Any

import plotly.graph_objects as go  # type: ignore[import-untyped]
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue

from db_import.db_import import update_database_from_excel
from routes.expense_routes import _query_filtered_expenses
from setup.setup_db import get_db, get_multi_year_db, list_known_years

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

        with closing(get_db(current_year)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT SUM(price_sgd) FROM expenses WHERE strftime('%m', date) = ?",
                (current_month,),
            )
            month_spend: float = cursor.fetchone()[0] or 0

            # Category breakdown for the donut chart
            cursor.execute(
                "SELECT category, SUM(price_sgd) FROM expenses "
                "WHERE strftime('%m', date) = ? AND strftime('%Y', date) = ? "
                "GROUP BY category ORDER BY SUM(price_sgd) DESC",
                (current_month, str(current_year)),
            )
            cat_rows: list[Any] = cursor.fetchall()

            # Budget progress data
            cursor.execute("SELECT id, category, monthly_amount FROM budgets")
            budget_rows: list[Any] = cursor.fetchall()

        # Recurring expenses and salary span year boundaries, so query across
        # all known year DBs using ATTACH to avoid missing cross-year entries.
        known_years = list_known_years() or [current_year]
        with get_multi_year_db(known_years) as (conn, alias_map):
            cursor = conn.cursor()

            recur_parts = []
            recur_params: list[str] = []
            for alias in alias_map.values():
                tbl = (
                    "recurring_expenses"
                    if alias == "main"
                    else f"{alias}.recurring_expenses"
                )
                recur_parts.append(
                    f"SELECT price_sgd FROM {tbl} "
                    "WHERE start_date <= ? AND (end_date = '' OR end_date >= ?)"
                )
                recur_params.extend([month_end, month_start])
            cursor.execute(
                f"SELECT SUM(price_sgd) FROM ({' UNION ALL '.join(recur_parts)})",
                recur_params,
            )
            month_recur_spend: float = cursor.fetchone()[0] or 0

            sal_parts = []
            sal_params: list[str] = []
            for alias in alias_map.values():
                tbl = "salary" if alias == "main" else f"{alias}.salary"
                sal_parts.append(
                    f"SELECT amount FROM {tbl} "
                    "WHERE start_date <= ? AND (end_date = '' OR end_date >= ?)"
                )
                sal_params.extend([month_end, month_start])
            cursor.execute(
                f"SELECT SUM(amount) FROM ({' UNION ALL '.join(sal_parts)})",
                sal_params,
            )
            month_salary: float = cursor.fetchone()[0] or 0

        total_month_spend = month_spend + month_recur_spend
        total_month_balance = month_salary - total_month_spend

        # Build category breakdown chart HTML
        category_chart_html: str | None
        if cat_rows:
            labels = [r[0] for r in cat_rows]
            values = [r[1] for r in cat_rows]
            fig = go.Figure(go.Pie(labels=labels, values=values, hole=0.4))
            fig.update_layout(
                title="This Month's Spending by Category",
                margin=dict(t=40, b=0, l=0, r=0),
                template="plotly_white",
                height=300,
            )
            category_chart_html = fig.to_html(full_html=False, include_plotlyjs="cdn")
        else:
            category_chart_html = None

        # Build budget progress entries
        cat_spend_map: dict[str, float] = {r[0]: r[1] for r in cat_rows}
        budget_progress: list[dict[str, Any]] = []
        for _, bcat, bamt in budget_rows:
            spent = cat_spend_map.get(bcat, 0) or 0
            pct = min(round(spent / bamt * 100, 1), 100) if bamt else 0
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

        return render_template(
            "index.html",
            monthly_spending=total_month_spend,
            monthly_balance=total_month_balance,
            datetime=datetime,
            category_chart_html=category_chart_html,
            budget_progress=budget_progress,
        )

    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500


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
        year_int = int(year_str)
        if year_int < 1000 or year_int > 9999:
            raise ValueError
    except (TypeError, ValueError):
        flash("Invalid year.", "danger")
        return redirect(url_for("index.expenses_list"))

    per_page = 20

    try:
        rows, columns = _query_filtered_expenses(
            year_int,
            month=month or None,
            category=category or None,
            q=q or None,
        )

        with closing(get_db(year_int)) as conn:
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
