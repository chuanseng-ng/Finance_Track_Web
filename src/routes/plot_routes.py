"""This module contains the routes for plotting expenditure."""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from typing import Any

import plotly.graph_objects as go
from flask import Blueprint, jsonify, render_template, request
from flask.typing import ResponseReturnValue

from setup.money import from_cents
from setup.setup_db import month_filter, query_multi_year, read_db, validate_year

plot_bp = Blueprint("plot", __name__)

logger = logging.getLogger(__name__)

# Longest custom range, in calendar years spanned (inclusive), to bound work.
MAX_CUSTOM_RANGE_YEARS = 10

# Design-system accent (--ft-accent in static/css/app.css, light theme).
ACCENT_COLOR = "#059669"


@plot_bp.route("/plot_expenditure")
def plot_expenditure() -> ResponseReturnValue:
    """Function to plot the monthly and yearly expenditure"""
    try:
        current_year = datetime.now().year
        current_month = datetime.now().strftime("%m")
        month_cond, month_key = month_filter(current_year, current_month)
        with read_db(current_year) as conn:
            cursor = conn.cursor()

            cursor.execute(
                "SELECT strftime('%d', date) as day, SUM(price_sgd) "
                f"FROM expenses WHERE {month_cond} GROUP BY day",
                (month_key,),
            )
            month_data: list[Any] = cursor.fetchall()

            cursor.execute(
                "SELECT strftime('%m', date) as month, SUM(price_sgd) "
                "FROM expenses WHERE strftime('%Y', date) = ? GROUP BY month",
                (str(current_year),),
            )
            year_data: list[Any] = cursor.fetchall()

        days = [int(day) for day, _ in month_data]
        month_expenses = [from_cents(expense) for _, expense in month_data]

        month_fig = go.Figure()
        month_fig.add_trace(
            go.Scatter(
                x=days,
                y=month_expenses,
                mode="lines+markers",
                marker=dict(size=8),
                line=dict(color=ACCENT_COLOR),
                hovertemplate=(
                    "<b>Day:</b> %{x}<br><b>Expenditure:</b> SGD %{y}<extra></extra>"
                ),
            )
        )
        month_fig.update_layout(
            title="Current Month's Expenditure",
            xaxis_title="Day",
            yaxis_title="Expenditure (SGD)",
            xaxis=dict(tickmode="linear"),
            template="plotly_white",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
        )
        month_plot_html: str = month_fig.to_html(
            full_html=False, include_plotlyjs=False
        )

        month_names = [
            "Jan",
            "Feb",
            "Mar",
            "Apr",
            "May",
            "Jun",
            "Jul",
            "Aug",
            "Sep",
            "Oct",
            "Nov",
            "Dec",
        ]
        months = [month_names[int(month) - 1] for month, _ in year_data]
        year_expenses = [from_cents(expense) for _, expense in year_data]

        year_fig = go.Figure()
        year_fig.add_trace(
            go.Scatter(
                x=months,
                y=year_expenses,
                mode="lines+markers",
                marker=dict(size=8),
                line=dict(color=ACCENT_COLOR),
                hovertemplate=(
                    "<b>Month:</b> %{x}<br><b>Expenditure:</b> SGD %{y}<extra></extra>"
                ),
            )
        )
        year_fig.update_layout(
            title="Current Year's Expenditure",
            xaxis_title="Month",
            yaxis_title="Expenditure (SGD)",
            template="plotly_white",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
        )
        year_plot_html: str = year_fig.to_html(full_html=False, include_plotlyjs=False)

        return render_template(
            "graph_plot.html",
            month_plot_html=month_plot_html,
            year_plot_html=year_plot_html,
        )
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500


@plot_bp.route("/plot_custom_expenditure")
def plot_custom_expenditure() -> ResponseReturnValue:
    """Function to plot expenditure for a custom date range"""
    try:
        start_date = request.args.get("start_date")
        end_date = request.args.get("end_date")

        if not start_date or not end_date:
            return jsonify({"error": "Start date and end date are required"}), 400

        try:
            start = datetime.strptime(start_date, "%Y-%m-%d")
            end = datetime.strptime(end_date, "%Y-%m-%d")
        except ValueError:
            return jsonify({"error": "Dates must be YYYY-MM-DD"}), 400
        if end < start:
            return jsonify({"error": "end_date must not be before start_date"}), 400
        if end.year - start.year + 1 > MAX_CUSTOM_RANGE_YEARS:
            return jsonify(
                {"error": f"Date range may span at most {MAX_CUSTOM_RANGE_YEARS} years"}
            ), 400
        start_date = start.strftime("%Y-%m-%d")
        end_date = end.strftime("%Y-%m-%d")

        # Read-only and batched: missing year files are skipped, never created.
        raw = query_multi_year(
            range(start.year, end.year + 1),
            lambda year, schema: (
                f"SELECT date, price_sgd FROM {schema}.expenses "
                "WHERE date BETWEEN ? AND ?",
                (max(start_date, f"{year}-01-01"), min(end_date, f"{year}-12-31")),
            ),
        )
        per_date: dict[str, int] = {}
        for day, cents in raw:
            per_date[day] = per_date.get(day, 0) + (cents or 0)
        rows: list[Any] = sorted(per_date.items())

        dates = [r[0] for r in rows]
        expenses = [from_cents(r[1]) for r in rows]

        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=expenses,
                mode="lines+markers",
                marker={"size": 8},
                line={"color": ACCENT_COLOR},
                hovertemplate=(
                    "<b>Date:</b> %{x}<br><b>Expenditure:</b> SGD %{y}<extra></extra>"
                ),
            )
        )
        fig.update_layout(
            title=f"Expenditure from {start_date} to {end_date}",
            xaxis_title="Date",
            yaxis_title="Expenditure (SGD)",
            xaxis={"tickformat": "%d %b"},
            template="plotly_white",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
        )

        plot_html: str = fig.to_html(full_html=False, include_plotlyjs=False)

        return render_template(
            "custom_plot.html",
            plot_html=plot_html,
            start_date=start_date,
            end_date=end_date,
        )
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500


@plot_bp.route("/plot_category_breakdown")
def plot_category_breakdown() -> ResponseReturnValue:
    """Donut chart of spending by category for a given year/month."""
    try:
        year_str = request.args.get("year", datetime.now().strftime("%Y"))
        month_str = request.args.get("month", datetime.now().strftime("%m"))
        try:
            year_int = validate_year(year_str)
            month_cond, month_key = month_filter(year_int, month_str)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        with read_db(year_int) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT category, SUM(price_sgd) FROM expenses "
                f"WHERE {month_cond} "
                "GROUP BY category ORDER BY SUM(price_sgd) DESC",
                (month_key,),
            )
            rows = cursor.fetchall()

        if rows:
            labels = [r[0] for r in rows]
            values = [from_cents(r[1]) for r in rows]
            fig = go.Figure(go.Pie(labels=labels, values=values, hole=0.4))
            fig.update_layout(
                title=f"Spending by Category — {year_int}/{str(month_str).zfill(2)}",
                template="plotly_white",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
            )
        else:
            fig = go.Figure()
            fig.update_layout(
                title=f"No data for {year_int}/{str(month_str).zfill(2)}",
                template="plotly_white",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
            )

        plot_html = fig.to_html(full_html=False, include_plotlyjs=False)
        return render_template(
            "category_breakdown.html",
            plot_html=plot_html,
            year=year_int,
            month=month_str,
        )
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500
