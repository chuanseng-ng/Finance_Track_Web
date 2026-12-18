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
from setup.money import rows_money_to_dollars, to_cents, to_positive_cents
from setup.setup_db import (
    db_exists,
    get_db,
    list_known_years,
    query_multi_year,
    validate_year,
)

recurring_bp = Blueprint("recurring", __name__)

logger = logging.getLogger(__name__)

_REQUIRED_FIELDS = ["start_date", "category", "item", "location", "price", "currency"]

# Fields editable on an existing recurring expense. start_date is immutable because
# it determines which expenses_{year}.db file the row lives in.
_EDIT_FIELDS = ["category", "item", "location", "price", "currency"]

_CONVERSION_ERROR = (
    "Currency conversion failed for '{currency}'. "
    "Check the currency code or try again later."
)
_PRICE_ERROR = "Price must be a number greater than zero."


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
        if months_count <= 0:
            raise ValueError("end_date must not be before start_date")
        return float(price_sgd) / months_count
    return float(price_sgd)


def _normalize_date(value: str) -> str:
    """Return a validated date as zero-padded YYYY-MM-DD ('' stays '')."""
    if not value:
        return ""
    return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")


def _validate_dates(start_date: str, end_date: str) -> str | None:
    """Return an error message if the dates are malformed or end < start."""
    try:
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d") if end_date else None
    except (TypeError, ValueError):
        return "Invalid date; expected YYYY-MM-DD."
    if end is not None and end < start:
        return "end_date must not be before start_date."
    return None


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

    # Open-ended is stored as '' (not NULL) so the dashboard filter
    # (end_date = '' OR end_date >= ?) counts it.
    end_date = data.get("end_date") or ""
    date_error = _validate_dates(data["start_date"], end_date)
    if date_error:
        return jsonify({"error": date_error}), 400
    start_date = _normalize_date(data["start_date"])
    end_date = _normalize_date(end_date)
    try:
        start_year = validate_year(start_date[:4])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        price_cents = to_positive_cents(data["price"])
    except ValueError:
        return jsonify({"error": _PRICE_ERROR}), 400

    try:
        price_sgd = setup_stg.to_sgd(data["price"], data["currency"])
        if price_sgd is None:
            return jsonify(
                {"error": _CONVERSION_ERROR.format(currency=data["currency"])}
            ), 502
        with closing(get_db(start_year)) as conn:
            cursor = conn.cursor()
            monthly_price = _compute_monthly_sgd(float(price_sgd), start_date, end_date)
            cursor.execute(
                """INSERT INTO recurring_expenses (start_date, end_date, category,
                    item, location, ori_price, currency, price_sgd)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    start_date,
                    end_date,
                    data["category"],
                    data["item"],
                    data["location"],
                    price_cents,
                    data["currency"],
                    to_cents(monthly_price),
                ),
            )
            conn.commit()
        return jsonify({"message": "Recurring expense added successfully"})
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500


@recurring_bp.route("/recurring", methods=["GET"])
def recurring_list() -> ResponseReturnValue:
    """Render the Active Recurring Expenses management page across all known years."""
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
    raw = query_multi_year(
        list_known_years(),
        lambda _year, schema: (
            f"SELECT {', '.join(columns)} FROM {schema}.recurring_expenses",
            (),
        ),
    )
    raw.sort(key=lambda r: r[1] or "", reverse=True)
    rows: list[Any] = rows_money_to_dollars(raw, columns)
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

    # Open-ended is stored as '' (not NULL) so the dashboard filter counts it.
    end_date = data.get("end_date") or ""
    try:
        year_int = validate_year(year)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        price_cents = to_positive_cents(data["price"])
    except ValueError:
        return jsonify({"error": _PRICE_ERROR}), 400
    if not db_exists(year_int):
        return jsonify({"error": "Record not found."}), 404

    try:
        with closing(get_db(year_int)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT start_date FROM recurring_expenses WHERE id = ?", (rec_id,)
            )
            existing = cursor.fetchone()
            if existing is None:
                return jsonify({"error": "Record not found."}), 404
            start_date = existing[0]
            date_error = _validate_dates(start_date, end_date)
            if date_error:
                return jsonify({"error": date_error}), 400
            end_date = _normalize_date(end_date)
            price_sgd = setup_stg.to_sgd(data["price"], data["currency"])
            if price_sgd is None:
                return jsonify(
                    {"error": _CONVERSION_ERROR.format(currency=data["currency"])}
                ), 502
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
                    price_cents,
                    data["currency"],
                    to_cents(monthly_price),
                    rec_id,
                ),
            )
            conn.commit()
        return jsonify({"success": True})
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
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
        year_int = validate_year(year)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not db_exists(year_int):
        return jsonify({"error": "Record not found."}), 404
    try:
        with closing(get_db(year_int)) as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM recurring_expenses WHERE id = ?", (rec_id,))
            if cursor.rowcount == 0:
                return jsonify({"error": "Record not found."}), 404
            conn.commit()
        return jsonify({"success": True})
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500
