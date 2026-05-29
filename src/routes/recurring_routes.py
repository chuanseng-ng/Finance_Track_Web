"""This module contains the routes for add_recurring."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Any

from flask import Blueprint, jsonify, request
from flask.typing import ResponseReturnValue

from setup import setup_stg
from setup.setup_db import get_db

recurring_bp = Blueprint("recurring", __name__)

_REQUIRED_FIELDS = ["start_date", "category", "item", "location", "price", "currency"]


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
        end_date: str | None = data.get("end_date")
        end_year: int | None
        if end_date:
            end_year = datetime.strptime(end_date, "%Y-%m-%d").year
        else:
            end_year = None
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
            monthly_price: float
            if end_year and end_date:
                months_count = (end_year - start_year) * 12 + (
                    datetime.strptime(end_date, "%Y-%m-%d").month
                    - datetime.strptime(data["start_date"], "%Y-%m-%d").month
                    + 1
                )
                monthly_price = float(price_sgd) / months_count
            else:
                monthly_price = float(price_sgd)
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
                    data["price"],
                    data["currency"],
                    monthly_price,
                ),
            )
            conn.commit()
        return jsonify({"message": "Recurring expense added successfully"})
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500
