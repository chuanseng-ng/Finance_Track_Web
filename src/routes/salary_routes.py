"""This module contains the routes for add_salary."""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta
from typing import Any

from flask import Blueprint, jsonify, request
from flask.typing import ResponseReturnValue

from repository import salary as salary_repo
from setup import setup_stg
from setup.money import to_positive_cents
from setup.setup_db import validate_year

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
        validate_year(start.year)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        to_positive_cents(data["amount"])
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
        # Closes any open-ended salary across all year DBs, then inserts.
        salary_repo.add_salary(
            start_date=start.strftime("%Y-%m-%d"),
            close_date=(start - timedelta(days=1)).strftime("%Y-%m-%d"),
            amount_sgd=amount_sgd,
            ori_amount=data["amount"],
            currency=data["currency"],
        )
        return jsonify({"message": "Salary added successfully"})

    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500
