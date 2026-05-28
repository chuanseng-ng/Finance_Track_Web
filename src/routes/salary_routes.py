"""This module contains the routes for add_salary."""

import sqlite3
import logging
from contextlib import closing
from datetime import datetime, timedelta
from flask import Blueprint, request, jsonify

from setup.setup_db import get_db
from setup import setup_stg

API_URL = setup_stg.get_api_url()

salary_bp = Blueprint("salary", __name__)

_REQUIRED_FIELDS = ["start_date", "amount", "currency"]


@salary_bp.route("/add_salary", methods=["POST"])
def add_salary():
    """Function to add a salary to the database"""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Request body must be JSON"}), 400
    missing = [f for f in _REQUIRED_FIELDS if f not in data]
    if missing:
        return jsonify({"error": f"Missing fields: {', '.join(missing)}"}), 400

    if not setup_stg.is_supported_currency(data["currency"]):
        return jsonify({"error": f"Unsupported currency code: {data['currency']}"}), 400

    try:
        start_year = datetime.strptime(data["start_date"], "%Y-%m-%d").year
        if API_URL:
            amount_sgd = setup_stg.convert_to_sgd(
                API_URL, data["amount"], data["currency"]
            )
            if amount_sgd is None:
                return jsonify(
                    {
                        "error": f"Currency conversion failed for '{data['currency']}'. "
                        "Check the currency code or try again later."
                    }
                ), 502
        else:
            amount_sgd = data["amount"]
        with closing(get_db(start_year)) as conn:
            cursor = conn.cursor()

            cursor.execute("SELECT COUNT(*) FROM salary")
            salary_count = cursor.fetchone()[0]

            if salary_count > 0:
                end_date = (
                    datetime.strptime(data["start_date"], "%Y-%m-%d")
                    - timedelta(days=1)
                ).strftime("%Y-%m-%d")
                cursor.execute(
                    "UPDATE salary SET end_date = ? WHERE end_date IS ?",
                    (end_date, ""),
                )

            cursor.execute(
                """INSERT INTO salary (start_date, end_date, amount)
                                      VALUES (?, ?, ?)""",
                (data["start_date"], "", amount_sgd),
            )
            conn.commit()
        return jsonify({"message": "Salary added successfully"})

    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500
