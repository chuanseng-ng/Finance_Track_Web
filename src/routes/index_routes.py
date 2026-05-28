"""This module contains the routes for the index page."""

import logging
import math
import sqlite3
from contextlib import closing
from datetime import datetime
from flask import Blueprint, render_template, jsonify, request, redirect, url_for, flash
import plotly.graph_objects as go

from setup.setup_db import get_db
from db_import.db_import import update_database_from_excel
from routes.expense_routes import _query_filtered_expenses

index_bp = Blueprint("index", __name__)


@index_bp.route("/")
def index():
    """Function to render the index page"""
    try:
        current_year = datetime.now().year
        current_month = datetime.now().strftime("%m")
        with closing(get_db(current_year)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT SUM(price_sgd) FROM expenses WHERE strftime('%m', date) = ?",
                (current_month,),
            )
            month_spend = cursor.fetchone()[0] or 0
            cursor.execute(
                "SELECT SUM(price_sgd) FROM recurring_expenses WHERE \
            (CAST(strftime('%m', start_date) AS INTEGER) <= ? AND \
            CAST(strftime('%Y', start_date) AS INTEGER) <= ?) AND \
            (end_date IS ? OR \
            (CAST(strftime('%m', end_date) AS INTEGER) >= ? AND \
            CAST(strftime('%Y', end_date) AS INTEGER) >= ?))",
                (
                    int(current_month),
                    int(current_year),
                    "",
                    int(current_month),
                    int(current_year),
                ),
            )
            month_recur_spend = cursor.fetchone()[0] or 0
            total_month_spend = month_spend + month_recur_spend

            cursor.execute(
                "SELECT SUM(amount) FROM salary WHERE \
            (CAST(strftime('%m', start_date) AS INTEGER) <= ? AND \
            CAST(strftime('%Y', start_date) AS INTEGER) <= ?) AND \
            (end_date IS ? OR \
            (CAST(strftime('%m', end_date) AS INTEGER) > ? AND \
            CAST(strftime('%Y', end_date) AS INTEGER) = ?) OR \
            (CAST(strftime('%Y', end_date) AS INTEGER) > ?))",
                (
                    int(current_month),
                    int(current_year),
                    "",
                    int(current_month),
                    int(current_year),
                    int(current_year),
                ),
            )
            month_salary = cursor.fetchone()[0] or 0

            # Category breakdown for the donut chart
            cursor.execute(
                "SELECT category, SUM(price_sgd) FROM expenses "
                "WHERE strftime('%m', date) = ? AND strftime('%Y', date) = ? "
                "GROUP BY category ORDER BY SUM(price_sgd) DESC",
                (current_month, str(current_year)),
            )
            cat_rows = cursor.fetchall()

            # Budget progress data
            cursor.execute("SELECT id, category, monthly_amount FROM budgets")
            budget_rows = cursor.fetchall()

        total_month_balance = month_salary - total_month_spend

        # Build category breakdown chart HTML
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
        cat_spend_map = {r[0]: r[1] for r in cat_rows}
        budget_progress = []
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
def upload_excel():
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
def expenses_list():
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
