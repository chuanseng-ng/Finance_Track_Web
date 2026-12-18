"""This module contains the routes for plotting expenditure."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Any

import plotly.graph_objects as go
from flask import Blueprint, jsonify, render_template, request
from flask.typing import ResponseReturnValue

from setup.money import from_cents
from setup.setup_db import get_db, get_multi_year_db

plot_bp = Blueprint("plot", __name__)

# Design-system accent (--ft-accent in static/css/app.css, light theme).
ACCENT_COLOR = "#059669"


@plot_bp.route("/plot_expenditure")
def plot_expenditure() -> ResponseReturnValue:
    """Function to plot the monthly and yearly expenditure"""
    try:
        current_year = datetime.now().year
        current_month = datetime.now().strftime("%m")
        with closing(get_db(current_year)) as conn:
            cursor = conn.cursor()

            cursor.execute(
                "SELECT strftime('%d', date) as day, SUM(price_sgd) "
                "FROM expenses WHERE strftime('%m', date) = ? GROUP BY day",
                (current_month,),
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
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500


@plot_bp.route("/plot_custom_expenditure")
def plot_custom_expenditure() -> ResponseReturnValue:
    """Function to plot expenditure for a custom date range"""
    try:
        start_date = request.args.get("start_date")
        end_date = request.args.get("end_date")

        if not start_date or not end_date:
            return jsonify({"error": "Start date and end date are required"}), 400

        start_date = datetime.strptime(start_date, "%Y-%m-%d").strftime("%Y-%m-%d")
        end_date = datetime.strptime(end_date, "%Y-%m-%d").strftime("%Y-%m-%d")
        start_year = int(start_date.split("-")[0])
        end_year = int(end_date.split("-")[0])

        years = range(start_year, end_year + 1)
        with get_multi_year_db(years) as (conn, alias_map):
            union_parts = []
            params: list[str] = []
            for year, alias in alias_map.items():
                year_start = max(start_date, f"{year}-01-01")
                year_end = min(end_date, f"{year}-12-31")
                tbl = "expenses" if alias == "main" else f"{alias}.expenses"
                union_parts.append(
                    f"SELECT date, price_sgd FROM {tbl} WHERE date BETWEEN ? AND ?"
                )
                params.extend([year_start, year_end])
            cursor = conn.cursor()
            cursor.execute(
                f"SELECT date, SUM(price_sgd) FROM ({' UNION ALL '.join(union_parts)}) "
                "GROUP BY date ORDER BY date",
                params,
            )
            rows: list[Any] = cursor.fetchall()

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
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500


@plot_bp.route("/plot_category_breakdown")
def plot_category_breakdown() -> ResponseReturnValue:
    """Donut chart of spending by category for a given year/month."""
    try:
        year_str = request.args.get("year", datetime.now().strftime("%Y"))
        month_str = request.args.get("month", datetime.now().strftime("%m"))
        year_int = int(year_str)
        with closing(get_db(year_int)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT category, SUM(price_sgd) FROM expenses "
                "WHERE strftime('%m', date) = ? AND strftime('%Y', date) = ? "
                "GROUP BY category ORDER BY SUM(price_sgd) DESC",
                (str(month_str).zfill(2), str(year_int)),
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
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500
