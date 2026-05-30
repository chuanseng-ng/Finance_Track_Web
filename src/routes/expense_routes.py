"""This module contains the routes for add_expense."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Any

from flask import Blueprint, jsonify, request
from flask.typing import ResponseReturnValue

from setup import setup_stg
from setup.money import MONEY_COLUMNS, rows_money_to_dollars, to_cents
from setup.setup_db import get_db

expense_bp = Blueprint("expense", __name__)

logging.basicConfig(level=logging.ERROR)

_REQUIRED_FIELDS = ["date", "category", "item", "location", "price", "currency"]

_ALLOWED_EDIT_COLUMNS: dict[str, str] = {
    "date": "date",
    "category": "category",
    "item": "item",
    "location": "location",
    "price": "price",
    "currency": "currency",
    "price_sgd": "price_sgd",
}


def _query_filtered_expenses(
    year: int,
    month: str | None = None,
    category: str | None = None,
    q: str | None = None,
) -> tuple[list[Any], list[str]]:
    """Return (rows, columns) for expenses in year with optional filters."""
    with closing(get_db(year)) as conn:
        cursor = conn.cursor()
        conditions = ["strftime('%Y', date) = ?"]
        params: list[str] = [str(year)]
        if month:
            conditions.append("strftime('%m', date) = ?")
            params.append(str(month).zfill(2))
        if category:
            conditions.append("category = ?")
            params.append(category)
        if q:
            escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like_val = f"%{escaped}%"
            conditions.append(
                "(item LIKE ? ESCAPE '\\' OR location LIKE ? ESCAPE '\\')"
            )
            params.extend([like_val, like_val])
        where = " AND ".join(conditions)
        cursor.execute(
            f"SELECT * FROM expenses WHERE {where} ORDER BY date DESC",
            params,
        )
        assert cursor.description is not None
        columns = [desc[0] for desc in cursor.description]
        rows = rows_money_to_dollars(cursor.fetchall(), columns)
    return rows, columns


@expense_bp.route("/add_expense", methods=["POST"])
def add_expense() -> ResponseReturnValue:
    """Function to add an expense to the database"""
    data: Any = request.get_json(silent=True)
    if data is None:
        return jsonify({"error": "Request body must be JSON"}), 400
    missing = [f for f in _REQUIRED_FIELDS if f not in data]
    if missing:
        return jsonify({"error": f"Missing fields: {', '.join(missing)}"}), 400

    if not setup_stg.is_supported_currency(data["currency"]):
        return jsonify({"error": f"Unsupported currency code: {data['currency']}"}), 400

    try:
        year = datetime.strptime(data["date"], "%Y-%m-%d").year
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
        with closing(get_db(year)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """INSERT INTO expenses (date, category, item, location, price,
                        currency, price_sgd) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    data["date"],
                    data["category"],
                    data["item"],
                    data["location"],
                    to_cents(data["price"]),
                    data["currency"],
                    to_cents(price_sgd),
                ),
            )
            conn.commit()
        return jsonify({"message": "Expense added successfully"})
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500


@expense_bp.route("/expense/<int:expense_id>/edit", methods=["POST"])
def edit_expense(expense_id: int) -> ResponseReturnValue:
    """Edit a single field on an expense record."""
    data: Any = request.get_json(silent=True)
    if data is None:
        return jsonify({"error": "Request body must be JSON"}), 400
    column = data.get("column")
    value = data.get("value")
    year = data.get("year")
    if column not in _ALLOWED_EDIT_COLUMNS:
        return jsonify({"error": "Invalid column name."}), 400
    if not year:
        return jsonify({"error": "Missing year."}), 400
    try:
        year_int = int(year)
        col = _ALLOWED_EDIT_COLUMNS[column]
        # Money columns are edited in dollars but stored as integer cents.
        stored_value = to_cents(value) if col in MONEY_COLUMNS else value
        with closing(get_db(year_int)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                f"UPDATE expenses SET {col} = ? WHERE id = ?",
                (stored_value, expense_id),
            )
            if cursor.rowcount == 0:
                return jsonify({"error": "Record not found."}), 404
            conn.commit()
        return jsonify({"success": True})
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500


@expense_bp.route("/expense/<int:expense_id>/delete", methods=["POST"])
def delete_expense(expense_id: int) -> ResponseReturnValue:
    """Delete an expense record."""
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
            cursor.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
            if cursor.rowcount == 0:
                return jsonify({"error": "Record not found."}), 404
            conn.commit()
        return jsonify({"success": True})
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500
