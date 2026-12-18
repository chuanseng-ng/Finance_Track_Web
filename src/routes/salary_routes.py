"""This module contains the routes for add_salary."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from typing import Any

from flask import Blueprint, jsonify, request
from flask.typing import ResponseReturnValue

from setup import setup_stg
from setup.money import to_cents, to_positive_cents
from setup.setup_db import get_db, list_known_years, validate_year

salary_bp = Blueprint("salary", __name__)

logger = logging.getLogger(__name__)

_REQUIRED_FIELDS = ["start_date", "amount", "currency"]


@salary_bp.route("/add_salary", methods=["POST"])
def add_salary() -> ResponseReturnValue:
    """Function to add a salary to the database"""
    data: Any = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Request body must be JSON"}), 400
    missing = [f for f in _REQUIRED_FIELDS if f not in data]
    if missing:
        return jsonify({"error": f"Missing fields: {', '.join(missing)}"}), 400

    if not setup_stg.is_supported_currency(data["currency"]):
        return jsonify({"error": f"Unsupported currency code: {data['currency']}"}), 400

    try:
        start = datetime.strptime(str(data["start_date"]), "%Y-%m-%d")
    except ValueError:
        return jsonify({"error": "Invalid date; expected YYYY-MM-DD."}), 400
    try:
        start_year = validate_year(start.year)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        amount_cents = to_positive_cents(data["amount"])
    except ValueError:
        return jsonify({"error": "Amount must be a number greater than zero."}), 400

    try:
        amount_sgd = setup_stg.to_sgd(data["amount"], data["currency"])
        if amount_sgd is None:
            return jsonify(
                {
                    "error": (
                        f"Currency conversion failed for '{data['currency']}'. "
                        "Check the currency code or try again later."
                    )
                }
            ), 502
        # Close any open-ended salary across all year DBs before inserting the new one.
        close_date = (start - timedelta(days=1)).strftime("%Y-%m-%d")
        for yr in list_known_years():
            with closing(get_db(yr)) as yr_conn:
                yr_conn.execute(
                    "UPDATE salary SET end_date = ? WHERE end_date = ''",
                    (close_date,),
                )
                yr_conn.commit()

        with closing(get_db(start_year)) as conn:
            conn.execute(
                "INSERT INTO salary "
                "(start_date, end_date, amount, ori_amount, currency) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    start.strftime("%Y-%m-%d"),
                    "",
                    to_cents(amount_sgd),
                    amount_cents,
                    data["currency"],
                ),
            )
            conn.commit()
        return jsonify({"message": "Salary added successfully"})

    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500
