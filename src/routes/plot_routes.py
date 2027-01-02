"""This module contains the routes for plotting expenditure."""

from __future__ import annotations

import logging
import sqlite3
from calendar import monthrange
from datetime import date, datetime

import plotly.graph_objects as go
from flask import Blueprint, render_template, request
from flask.typing import ResponseReturnValue
from flask_babel import gettext

from repository import expenses as expense_repo
from repository import recurring as recurring_repo
from routes.errors import error_page
from setup import clock
from setup.charts import (
    PIE_CAPTION,
    PIE_LAYOUT,
    category_pie,
    figure_html,
    recurring_label,
    spending_bars,
    spending_summary,
)
from setup.i18n import day_month, month_abbr, month_year
from setup.setup_db import month_filter, validate_year

plot_bp = Blueprint("plot", __name__)

logger = logging.getLogger(__name__)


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
        by_day = dict(month_data)
        days_in_month = monthrange(today.year, today.month)[1]
        # Every day and month so far gets its place, spent or not.
        month_rows = [
            (day, by_day.get(day, 0.0))
            for day in range(1, max([today.day, *by_day]) + 1)
        ]
        year_rows = [
            (month_abbr(month), by_month.get(month, 0.0))
            for month in range(1, max([today.month, *by_month]) + 1)
        ]
        return render_template(
            "graph_plot.html",
            month_plot_html=spending_bars(
                # The axis runs to the month's end, so bars keep their size.
                [(d, by_day.get(d, 0.0)) for d in range(1, days_in_month + 1)]
            ),
            month_summary=spending_summary(
                [(day_month(today.replace(day=day)), v) for day, v in month_rows]
            ),
            month_rows=month_rows,
            year_plot_html=spending_bars(
                [(month_abbr(m), by_month.get(m, 0.0)) for m in range(1, 13)]
            ),
            year_summary=spending_summary(year_rows),
            year_rows=year_rows,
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
            return _range_error(gettext("Choose both a From and a To date."))

        try:
            start = datetime.strptime(start_date, "%Y-%m-%d")
            end = datetime.strptime(end_date, "%Y-%m-%d")
        except ValueError:
            return _range_error(gettext("Enter both dates as YYYY-MM-DD."))
        if end < start:
            return _range_error(
                gettext("The To date must not be before the From date.")
            )
        start_date = start.strftime("%Y-%m-%d")
        end_date = end.strftime("%Y-%m-%d")

        # One indexed, read-only GROUP BY over finance.db (idx_expenses_date), so
        # the range needs no cap: the result has at most one point per day.
        rows = expense_repo.range_daily_totals(start_date, end_date)
        # Day-wide bars get too thin to see past a year: show months instead.
        by_month = (end - start).days > 366
        if by_month:
            first = start.year * 12 + start.month - 1
            last = end.year * 12 + end.month - 1
            totals = {
                f"{m // 12}-{m % 12 + 1:02d}": 0.0 for m in range(first, last + 1)
            }
            for day, amount in rows:
                totals[day[:7]] += amount
            rows = list(totals.items())
        return render_template(
            "custom_plot.html",
            plot_html=spending_bars(rows, daily_dates=not by_month),
            summary=spending_summary(rows),
            rows=rows,
            by_month=by_month,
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
                margin={"t": 16},
                template="plotly_white",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
            )
        else:
            fig = go.Figure()
            fig.update_layout(
                title=gettext(
                    "No data for %(month)s",
                    month=month_year(date(year_int, int(month_str), 1)),
                ),
                template="plotly_white",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
            )

        labelled = rows + [(recurring_label(c), v) for c, v in recurring]
        plot_html = figure_html(
            fig, alt=gettext("Donut chart.") + " " + spending_summary(labelled)
        )
        return render_template(
            "category_breakdown.html",
            rows=labelled,
            plot_html=plot_html,
            pie_caption=PIE_CAPTION if recurring else None,
            year=year_int,
            month=month_str,
        )
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return error_page(500)
