"""This module contains the routes for recurring expenses (add/list/edit/delete)."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Any

from flask import Blueprint, jsonify, render_template, request
from flask.typing import ResponseReturnValue

from setup import setup_stg
from setup.money import rows_money_to_dollars, to_cents
from setup.setup_db import get_db, get_multi_year_db, list_known_years

recurring_bp = Blueprint("recurring", __name__)

_REQUIRED_FIELDS = ["start_date", "category", "item", "location", "price", "currency"]

# Fields editable on an existing recurring expense. start_date is immutable because
# it determines which expenses_{year}.db file the row lives in.
_EDIT_FIELDS = ["category", "item", "location", "price", "currency"]


def _compute_monthly_sgd(
    price_sgd: float, start_date: str, end_date: str | None
) -> float:
    """Amortize a recurring SGD total over its active months.

    With an end_date, divide the total by the inclusive month span between
    start_date and end_date; otherwise the total is the monthly amount (open-ended).
    """
    if end_date:
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d")
        months_count = (end.year - start.year) * 12 + (end.month - start.month) + 1
        return float(price_sgd) / months_count
    return float(price_sgd)


@recurring_bp.route("/add_recurring", methods=["POST"])
def add_recurring() -> ResponseReturnValue:
    """Function to add a recurring expense to the database"""
    data: Any = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Request body must be JSON"}), 400
    missing = [f for f in _REQUIRED_FIELDS if f not in data]
    if missing:
        return jsonify({"error": f"Missing fields: {', '.join(missing)}"}), 400

    if not setup_stg.is_supported_currency(data["currency"]):
        return jsonify({"error": f"Unsupported currency code: {data['currency']}"}), 400

    try:
        start_year = datetime.strptime(data["start_date"], "%Y-%m-%d").year
        # Open-ended is stored as '' (not NULL) so the dashboard filter
        # (end_date = '' OR end_date >= ?) counts it.
        end_date = data.get("end_date") or ""
        if end_date:
            datetime.strptime(end_date, "%Y-%m-%d")
        api_url = setup_stg.get_api_url()
        if api_url:
            price_sgd = setup_stg.convert_to_sgd(
                api_url, data["price"], data["currency"]
            )
            if price_sgd is None:
                return jsonify(
                    {
                        "error": (
                            f"Currency conversion failed for '{data['currency']}'. "
                            "Check the currency code or try again later."
                        )
                    }
                ), 502
        else:
            price_sgd = data["price"]
        with closing(get_db(start_year)) as conn:
            cursor = conn.cursor()
            monthly_price = _compute_monthly_sgd(
                float(price_sgd), data["start_date"], end_date
            )
            cursor.execute(
                """INSERT INTO recurring_expenses (start_date, end_date, category,
                    item, location, ori_price, currency, price_sgd)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    data["start_date"],
                    end_date,
                    data["category"],
                    data["item"],
                    data["location"],
                    to_cents(data["price"]),
                    data["currency"],
                    to_cents(monthly_price),
                ),
            )
            conn.commit()
        return jsonify({"message": "Recurring expense added successfully"})
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500


@recurring_bp.route("/recurring", methods=["GET"])
def recurring_list() -> ResponseReturnValue:
    """Render the Active Recurring Expenses management page across all known years."""
    known_years = list_known_years() or [datetime.now().year]
    with get_multi_year_db(known_years) as (conn, alias_map):
        cursor = conn.cursor()
        parts = []
        for alias in alias_map.values():
            tbl = (
                "recurring_expenses"
                if alias == "main"
                else f"{alias}.recurring_expenses"
            )
            parts.append(
                "SELECT id, start_date, end_date, category, item, location, "
                f"ori_price, currency, price_sgd FROM {tbl}"
            )
        union = " UNION ALL ".join(parts)
        cursor.execute(f"SELECT * FROM ({union}) ORDER BY start_date DESC")
        columns = [
            "id",
            "start_date",
            "end_date",
            "category",
            "item",
            "location",
            "ori_price",
            "currency",
            "price_sgd",
        ]
        rows: list[Any] = rows_money_to_dollars(cursor.fetchall(), columns)
    return render_template("recurring_list.html", rows=rows)


@recurring_bp.route("/recurring/<int:rec_id>/edit", methods=["POST"])
def edit_recurring(rec_id: int) -> ResponseReturnValue:
    """Edit a recurring expense, re-running conversion and re-amortizing price_sgd."""
    data: Any = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Request body must be JSON"}), 400
    missing = [f for f in _EDIT_FIELDS if f not in data]
    if missing:
        return jsonify({"error": f"Missing fields: {', '.join(missing)}"}), 400
    year = data.get("year")
    if not year:
        return jsonify({"error": "Missing year."}), 400
    if not setup_stg.is_supported_currency(data["currency"]):
        return jsonify({"error": f"Unsupported currency code: {data['currency']}"}), 400

    try:
        year_int = int(year)
        # Open-ended is stored as '' (not NULL) so the dashboard filter counts it.
        end_date = data.get("end_date") or ""
        if end_date:
            datetime.strptime(end_date, "%Y-%m-%d")
        with closing(get_db(year_int)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT start_date FROM recurring_expenses WHERE id = ?", (rec_id,)
            )
            existing = cursor.fetchone()
            if existing is None:
                return jsonify({"error": "Record not found."}), 404
            start_date = existing[0]
            api_url = setup_stg.get_api_url()
            if api_url:
                price_sgd = setup_stg.convert_to_sgd(
                    api_url, data["price"], data["currency"]
                )
                if price_sgd is None:
                    return jsonify(
                        {
                            "error": (
                                f"Currency conversion failed for '{data['currency']}'. "
                                "Check the currency code or try again later."
                            )
                        }
                    ), 502
            else:
                price_sgd = data["price"]
            monthly_price = _compute_monthly_sgd(float(price_sgd), start_date, end_date)
            cursor.execute(
                """UPDATE recurring_expenses SET end_date = ?, category = ?, item = ?,
                    location = ?, ori_price = ?, currency = ?, price_sgd = ?
                    WHERE id = ?""",
                (
                    end_date,
                    data["category"],
                    data["item"],
                    data["location"],
                    to_cents(data["price"]),
                    data["currency"],
                    to_cents(monthly_price),
                    rec_id,
                ),
            )
            conn.commit()
        return jsonify({"success": True})
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500


@recurring_bp.route("/recurring/<int:rec_id>/delete", methods=["POST"])
def delete_recurring(rec_id: int) -> ResponseReturnValue:
    """Delete a recurring expense record."""
    data: Any = request.get_json(silent=True)
    if data is None:
        return jsonify({"error": "Request body must be JSON"}), 400
    year = data.get("year")
    if not year:
        return jsonify({"error": "Missing year."}), 400
    try:
        year_int = int(year)
        with closing(get_db(year_int)) as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM recurring_expenses WHERE id = ?", (rec_id,))
            if cursor.rowcount == 0:
                return jsonify({"error": "Record not found."}), 404
            conn.commit()
        return jsonify({"success": True})
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500
