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
from setup.money import to_cents
from setup.setup_db import get_db, list_known_years

salary_bp = Blueprint("salary", __name__)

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
        start_year = datetime.strptime(data["start_date"], "%Y-%m-%d").year
        api_url = setup_stg.get_api_url()
        if api_url:
            amount_sgd = setup_stg.convert_to_sgd(
                api_url, data["amount"], data["currency"]
            )
            if amount_sgd is None:
                return jsonify(
                    {
                        "error": (
                            f"Currency conversion failed for '{data['currency']}'. "
                            "Check the currency code or try again later."
                        )
                    }
                ), 502
        else:
            amount_sgd = data["amount"]
        # Close any open-ended salary across all year DBs before inserting the new one.
        close_date = (
            datetime.strptime(data["start_date"], "%Y-%m-%d") - timedelta(days=1)
        ).strftime("%Y-%m-%d")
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
                    data["start_date"],
                    "",
                    to_cents(amount_sgd),
                    to_cents(data["amount"]),
                    data["currency"],
                ),
            )
            conn.commit()
        return jsonify({"message": "Salary added successfully"})

    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500
