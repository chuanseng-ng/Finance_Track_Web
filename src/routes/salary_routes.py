"""Salary routes: add a salary, the Income page, and salary edits."""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from typing import Any

from flask import Blueprint, jsonify, render_template, request
from flask.typing import ResponseReturnValue
from flask_babel import gettext, lazy_gettext

from repository import ConversionFailed, InvalidEdit
from repository import salary as salary_repo
from repository.common import check_text_length
from setup import setup_stg
from setup.money import to_positive_cents
from setup.setup_db import validate_year

salary_bp = Blueprint("salary", __name__)

logger = logging.getLogger(__name__)

_REQUIRED_FIELDS = ["start_date", "amount", "currency"]

_AMOUNT_ERROR = lazy_gettext("Amount must be a number greater than zero.")


@salary_bp.route("/add_salary", methods=["POST"])
def add_salary() -> ResponseReturnValue:
    """Function to add a salary to the database"""
    data: Any = request.get_json(silent=True)
    if not data:
        return jsonify({"error": gettext("Request body must be JSON")}), 400
    missing = [f for f in _REQUIRED_FIELDS if f not in data]
    if missing:
        return jsonify(
            {"error": gettext("Missing fields: %(fields)s", fields=", ".join(missing))}
        ), 400

    if not setup_stg.is_supported_currency(data["currency"]):
        return jsonify(
            {
                "error": gettext(
                    "Unsupported currency code: %(code)s", code=data["currency"]
                )
            }
        ), 400

    try:
        start = datetime.strptime(str(data["start_date"]), "%Y-%m-%d")
    except ValueError:
        return jsonify({"error": gettext("Invalid date; expected YYYY-MM-DD.")}), 400
    try:
        validate_year(start.year)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        to_positive_cents(data["amount"])
    except ValueError:
        return jsonify({"error": str(_AMOUNT_ERROR)}), 400
    employer = str(data.get("employer") or "").strip()
    try:
        check_text_length(employer=employer)
    except InvalidEdit as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        amount_sgd = setup_stg.to_sgd(data["amount"], data["currency"])
        if amount_sgd is None:
            return jsonify({"error": str(ConversionFailed(data["currency"]))}), 502
        salary_repo.add_salary(
            start_date=start.strftime("%Y-%m-%d"),
            amount_sgd=amount_sgd,
            ori_amount=data["amount"],
            currency=data["currency"],
            employer=employer,
        )
        return jsonify({"message": gettext("Salary added successfully")})

    except InvalidEdit as exc:
        return jsonify({"error": str(exc)}), 400
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": gettext("An internal error has occurred!")}), 500


@salary_bp.route("/income", methods=["GET"])
def income() -> ResponseReturnValue:
    """The Income page: add a salary, and every salary so far, newest first."""
    salaries = salary_repo.list_salaries()
    return render_template(
        "income.html",
        salaries=salaries,
        current=next((s for s in salaries if s.is_current), None),
    )


@salary_bp.route("/salary/<int:salary_id>/edit", methods=["POST"])
def edit_salary(salary_id: int) -> ResponseReturnValue:
    """Change a salary's amount, currency or employer.

    The dates stay as they are: each salary ends the day before the next
    starts, so moving one would leave a gap or an overlap.
    """
    data: Any = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": gettext("Request body must be JSON")}), 400
    missing = [f for f in ("amount", "currency") if f not in data]
    if missing:
        return jsonify(
            {"error": gettext("Missing fields: %(fields)s", fields=", ".join(missing))}
        ), 400
    if not setup_stg.is_supported_currency(data["currency"]):
        return jsonify(
            {
                "error": gettext(
                    "Unsupported currency code: %(code)s", code=data["currency"]
                )
            }
        ), 400
    try:
        to_positive_cents(data["amount"])
    except ValueError:
        return jsonify({"error": str(_AMOUNT_ERROR)}), 400
    employer = str(data.get("employer") or "").strip()
    try:
        check_text_length(employer=employer)
    except InvalidEdit as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        amount_sgd = setup_stg.to_sgd(data["amount"], data["currency"])
        if amount_sgd is None:
            return jsonify({"error": str(ConversionFailed(data["currency"]))}), 502
        if not salary_repo.update_salary(
            salary_id,
            amount_sgd=amount_sgd,
            ori_amount=data["amount"],
            currency=data["currency"],
            employer=employer,
        ):
            return jsonify({"error": gettext("Record not found.")}), 404
        return jsonify({"success": True, "id": salary_id})
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": gettext("An internal error has occurred!")}), 500


@salary_bp.route("/salary/<int:salary_id>/delete", methods=["POST"])
def delete_salary(salary_id: int) -> ResponseReturnValue:
    """Permanently delete a salary; the one before it takes over its dates."""
    try:
        if not salary_repo.delete_salary(salary_id):
            return jsonify({"error": gettext("Record not found.")}), 404
        return jsonify({"success": True, "id": salary_id})
    except (ValueError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": gettext("An internal error has occurred!")}), 500
