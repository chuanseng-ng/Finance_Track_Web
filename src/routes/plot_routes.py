"""This module contains the routes for plotting expenditure."""

import sqlite3
import logging
from contextlib import closing
from datetime import datetime
from flask import Blueprint, request, render_template, jsonify
import plotly.graph_objects as go

from setup.setup_db import get_db

plot_bp = Blueprint("plot", __name__)


@plot_bp.route("/plot_expenditure")
def plot_expenditure():
    """Function to plot the monthly and yearly expenditure"""
    try:
        current_year = datetime.now().strftime("%Y")
        current_month = datetime.now().strftime("%m")
        with closing(get_db(current_year)) as conn:
            cursor = conn.cursor()

            cursor.execute(
                "SELECT strftime('%d', date) as day, SUM(price_sgd) FROM expenses WHERE strftime('%m', date) = ? GROUP BY day",
                (current_month,),
            )
            month_data = cursor.fetchall()

            cursor.execute(
                "SELECT strftime('%m', date) as month, SUM(price_sgd) FROM expenses WHERE strftime('%Y', date) = ? GROUP BY month",
                (current_year,),
            )
            year_data = cursor.fetchall()

        days = [int(day) for day, _ in month_data]
        month_expenses = [expense for _, expense in month_data]

        month_fig = go.Figure()
        month_fig.add_trace(
            go.Scatter(
                x=days,
                y=month_expenses,
                mode="lines+markers",
                marker=dict(size=8),
                line=dict(color="blue"),
                hovertemplate="<b>Day:</b> %{x}<br><b>Expenditure:</b> SGD %{y}<extra></extra>",
            )
        )
        month_fig.update_layout(
            title="Current Month's Expenditure",
            xaxis_title="Day",
            yaxis_title="Expenditure (SGD)",
            xaxis=dict(tickmode="linear"),
            template="plotly_white",
        )
        month_plot_html = month_fig.to_html(full_html=False)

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
        year_expenses = [expense for _, expense in year_data]

        year_fig = go.Figure()
        year_fig.add_trace(
            go.Scatter(
                x=months,
                y=year_expenses,
                mode="lines+markers",
                marker=dict(size=8),
                line=dict(color="green"),
                hovertemplate="<b>Month:</b> %{x}<br><b>Expenditure:</b> SGD %{y}<extra></extra>",
            )
        )
        year_fig.update_layout(
            title="Current Year's Expenditure",
            xaxis_title="Month",
            yaxis_title="Expenditure (SGD)",
            template="plotly_white",
        )
        year_plot_html = year_fig.to_html(full_html=False)

        return render_template(
            "graph_plot.html",
            month_plot_html=month_plot_html,
            year_plot_html=year_plot_html,
        )
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500


@plot_bp.route("/plot_custom_expenditure")
def plot_custom_expenditure():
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

        custom_data = []

        for year in range(start_year, end_year + 1):
            with closing(get_db(year)) as conn:
                cursor = conn.cursor()

                year_start_date = max(start_date, f"{year}-01-01")
                year_end_date = min(end_date, f"{year}-12-31")

                cursor.execute(
                    """
                    SELECT date, SUM(price_sgd)
                    FROM expenses
                    WHERE date BETWEEN ? AND ?
                    GROUP BY date
                    """,
                    (year_start_date, year_end_date),
                )
                custom_data.extend(
                    [
                        (
                            datetime.strptime(
                                row[0].split(" ")[0], "%Y-%m-%d"
                            ).strftime("%Y-%m-%d"),
                            row[1],
                        )
                        for row in cursor.fetchall()
                    ]
                )

        custom_data.sort(key=lambda x: x[0])
        dates = [date for date, _ in custom_data]
        expenses = [expense for _, expense in custom_data]

        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=expenses,
                mode="lines+markers",
                marker={"size": 8},
                line={"color": "blue"},
                hovertemplate="<b>Date:</b> %{x}<br><b>Expenditure:</b> SGD %{y}<extra></extra>",
            )
        )
        fig.update_layout(
            title=f"Expenditure from {start_date} to {end_date}",
            xaxis_title="Date",
            yaxis_title="Expenditure (SGD)",
            xaxis={"tickformat": "%d %b"},
            template="plotly_white",
        )

        plot_html = fig.to_html(full_html=False)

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
def plot_category_breakdown():
    """Donut chart of spending by category for a given year/month."""
    try:
        year = request.args.get("year", datetime.now().strftime("%Y"))
        month = request.args.get("month", datetime.now().strftime("%m"))
        with closing(get_db(year)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT category, SUM(price_sgd) FROM expenses "
                "WHERE strftime('%m', date) = ? AND strftime('%Y', date) = ? "
                "GROUP BY category ORDER BY SUM(price_sgd) DESC",
                (str(month).zfill(2), str(year)),
            )
            rows = cursor.fetchall()

        if rows:
            labels = [r[0] for r in rows]
            values = [r[1] for r in rows]
            fig = go.Figure(go.Pie(labels=labels, values=values, hole=0.4))
            fig.update_layout(
                title=f"Spending by Category — {year}/{str(month).zfill(2)}",
                template="plotly_white",
            )
        else:
            fig = go.Figure()
            fig.update_layout(
                title=f"No data for {year}/{str(month).zfill(2)}",
                template="plotly_white",
            )

        plot_html = fig.to_html(full_html=False)
        return render_template(
            "category_breakdown.html",
            plot_html=plot_html,
            year=year,
            month=month,
        )
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500
