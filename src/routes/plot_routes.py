"""This module contains the routes for plotting expenditure."""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime

import plotly.graph_objects as go
from flask import Blueprint, render_template, request
from flask.typing import ResponseReturnValue

from repository import expenses as expense_repo
from repository import recurring as recurring_repo
from routes.errors import error_page
from setup import clock
from setup.charts import PIE_CAPTION, PIE_LAYOUT, category_pie, figure_html
from setup.setup_db import month_filter, validate_year

plot_bp = Blueprint("plot", __name__)

logger = logging.getLogger(__name__)


# Design-system accent (--ft-accent in static/css/app.css, light theme).
ACCENT_COLOR = "#0b5d73"


@plot_bp.route("/plot_expenditure")
def plot_expenditure() -> ResponseReturnValue:
    """Function to plot the monthly and yearly expenditure"""
    try:
        today = clock.now()
        current_year = today.year
        current_month = today.strftime("%m")
        month_data = expense_repo.daily_totals(current_year, current_month)
        # Recurring costs belong to a month, not a day: only the year chart
        # can include them (up to this month).
        by_month = dict(expense_repo.monthly_totals(current_year))
        for month in range(1, today.month + 1):
            recurring_total = recurring_repo.month_totals(current_year, month).total_sgd
            if recurring_total:
                by_month[month] = by_month.get(month, 0) + recurring_total
        year_data = sorted(by_month.items())

        days = [day for day, _ in month_data]
        month_expenses = [expense for _, expense in month_data]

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
        month_plot_html = figure_html(month_fig)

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
        months = [month_names[month - 1] for month, _ in year_data]
        year_expenses = [expense for _, expense in year_data]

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
        year_plot_html = figure_html(year_fig)

        return render_template(
            "graph_plot.html",
            month_plot_html=month_plot_html,
            year_plot_html=year_plot_html,
        )
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return error_page(500)


def _range_error(message: str) -> ResponseReturnValue:
    """The date form again, as filled in, with what to fix."""
    return (
        render_template(
            "custom_plot.html",
            plot_html=None,
            start_date=request.args.get("start_date", ""),
            end_date=request.args.get("end_date", ""),
            error=message,
        ),
        400,
    )


@plot_bp.route("/plot_custom_expenditure")
def plot_custom_expenditure() -> ResponseReturnValue:
    """Function to plot expenditure for a custom date range"""
    try:
        start_date = request.args.get("start_date")
        end_date = request.args.get("end_date")

        if not start_date and not end_date:
            # Reports > Custom date range: the form, defaulting to this month.
            today = clock.now()
            return render_template(
                "custom_plot.html",
                plot_html=None,
                start_date=today.replace(day=1).strftime("%Y-%m-%d"),
                end_date=today.strftime("%Y-%m-%d"),
            )
        if not start_date or not end_date:
            return _range_error("Choose both a From and a To date.")

        try:
            start = datetime.strptime(start_date, "%Y-%m-%d")
            end = datetime.strptime(end_date, "%Y-%m-%d")
        except ValueError:
            return _range_error("Enter both dates as YYYY-MM-DD.")
        if end < start:
            return _range_error("The To date must not be before the From date.")
        start_date = start.strftime("%Y-%m-%d")
        end_date = end.strftime("%Y-%m-%d")

        # One indexed, read-only GROUP BY over finance.db (idx_expenses_date), so
        # the range needs no cap: the result has at most one point per day.
        rows = expense_repo.range_daily_totals(start_date, end_date)
        dates = [r[0] for r in rows]
        expenses = [r[1] for r in rows]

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

        plot_html = figure_html(fig)

        return render_template(
            "custom_plot.html",
            plot_html=plot_html,
            start_date=start_date,
            end_date=end_date,
        )
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return error_page(500)


@plot_bp.route("/plot_category_breakdown")
def plot_category_breakdown() -> ResponseReturnValue:
    """Donut chart of spending by category for a given year/month."""
    try:
        year_str = request.args.get("year", clock.now().strftime("%Y"))
        month_str = request.args.get("month", clock.now().strftime("%m"))
        try:
            year_int = validate_year(year_str)
            month_filter(year_int, month_str)  # validates 1-12
        except ValueError as exc:
            return error_page(400, str(exc))
        rows = expense_repo.category_totals(year_int, month_str)
        recurring = recurring_repo.month_totals(year_int, int(month_str)).by_category

        if rows or recurring:
            fig = go.Figure(category_pie(rows, recurring))
            fig.update_layout(
                PIE_LAYOUT,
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

        plot_html = figure_html(fig)
        return render_template(
            "category_breakdown.html",
            plot_html=plot_html,
            pie_caption=PIE_CAPTION if recurring else None,
            year=year_int,
            month=month_str,
        )
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return error_page(500)
