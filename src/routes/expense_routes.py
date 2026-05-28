"""This module contains the routes for add_expense."""

import sqlite3
import logging
from contextlib import closing
from datetime import datetime
from flask import Blueprint, request, jsonify

from setup.setup_db import get_db
from setup import setup_stg

API_URL = setup_stg.get_api_url()

expense_bp = Blueprint("expense", __name__)

logging.basicConfig(level=logging.ERROR)

_REQUIRED_FIELDS = ["date", "category", "item", "location", "price", "currency"]


@expense_bp.route("/add_expense", methods=["POST"])
def add_expense():
    """Function to add an expense to the database"""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Request body must be JSON"}), 400
    missing = [f for f in _REQUIRED_FIELDS if f not in data]
    if missing:
        return jsonify({"error": f"Missing fields: {', '.join(missing)}"}), 400

    if not setup_stg.is_supported_currency(data["currency"]):
        return jsonify({"error": f"Unsupported currency code: {data['currency']}"}), 400

    try:
        year = datetime.strptime(data["date"], "%Y-%m-%d").year
        if API_URL:
            price_sgd = setup_stg.convert_to_sgd(
                API_URL, data["price"], data["currency"]
            )
            if price_sgd is None:
                return jsonify(
                    {
                        "error": f"Currency conversion failed for '{data['currency']}'. "
                        "Check the currency code or try again later."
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
                    data["price"],
                    data["currency"],
                    price_sgd,
                ),
            )
            conn.commit()
        return jsonify({"message": "Expense added successfully"})
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500
