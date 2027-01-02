"""This module contains the routes for adding, editing and deleting expenses."""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from typing import Any

from flask import Blueprint, jsonify, request, url_for
from flask.typing import ResponseReturnValue
from flask_babel import gettext

from repository import ConversionFailed, InvalidEdit, RecordNotFound, categories
from repository import expenses as expense_repo
from repository import trash as trash_repo
from repository.common import check_text_length
from setup import setup_stg
from setup.money import to_positive_cents
from setup.setup_db import validate_year

expense_bp = Blueprint("expense", __name__)

logger = logging.getLogger(__name__)

_REQUIRED_FIELDS = ["date", "category", "item", "location", "price", "currency"]


class _BadRequest(ValueError):
    """Client error carrying the message to return with a 400."""


def _parse_date(value: Any) -> datetime:
    """Parse a YYYY-MM-DD date string or raise _BadRequest."""
    try:
        return datetime.strptime(str(value), "%Y-%m-%d")
    except (TypeError, ValueError):
        raise _BadRequest(gettext("Invalid date; expected YYYY-MM-DD.")) from None


def _parse_year(value: Any) -> int:
    """validate_year() that raises _BadRequest."""
    try:
        return validate_year(value)
    except ValueError as exc:
        raise _BadRequest(str(exc)) from None


def _check_price(value: Any) -> None:
    """Raise _BadRequest unless ``value`` is a price greater than zero."""
    try:
        to_positive_cents(value)
    except ValueError:
        raise _BadRequest(
            gettext("Price must be a number greater than zero.")
        ) from None


@expense_bp.route("/add_expense", methods=["POST"])
def add_expense() -> ResponseReturnValue:
    """Function to add an expense to the database"""
    data: Any = request.get_json(silent=True)
    if not isinstance(data, dict):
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
        expense_date = _parse_date(data["date"])
        _parse_year(expense_date.year)
        _check_price(data["price"])
        check_text_length(item=data["item"], location=data["location"])
        category = categories.canonical(data["category"])
    except (_BadRequest, InvalidEdit) as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        price_sgd = setup_stg.to_sgd(data["price"], data["currency"])
        if price_sgd is None:
            return jsonify({"error": str(ConversionFailed(data["currency"]))}), 502
        expense_repo.add_expense(
            date=expense_date.strftime("%Y-%m-%d"),
            category=category,
            item=data["item"],
            location=data["location"],
            price=data["price"],
            currency=data["currency"],
            price_sgd=price_sgd,
        )
        return jsonify({"message": gettext("Expense added successfully")})
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": gettext("An internal error has occurred!")}), 500


@expense_bp.route("/expense/<int:expense_id>/edit", methods=["POST"])
def edit_expense(expense_id: int) -> ResponseReturnValue:
    """Edit an expense, keeping price_sgd consistent.

    - Changing price or currency re-runs conversion and updates price, currency
      and price_sgd together.
    - Changing the date into another year keeps the row (and id); the response
      carries its ``id``, new ``year`` and ``moved`` (the year changed).

    See :func:`repository.expenses.edit_expense`.
    """
    data: Any = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": gettext("Request body must be JSON")}), 400
    if not data.get("year"):
        return jsonify({"error": gettext("Missing year.")}), 400
    try:
        fields = expense_repo.parse_edit_fields(data)
        year = _parse_year(data["year"])
    except (InvalidEdit, _BadRequest) as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        result = expense_repo.edit_expense(year, expense_id, fields)
    except RecordNotFound:
        return jsonify({"error": gettext("Record not found.")}), 404
    except InvalidEdit as exc:
        return jsonify({"error": str(exc)}), 400
    except ConversionFailed as exc:
        return jsonify({"error": str(exc)}), 502
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": gettext("An internal error has occurred!")}), 500
    return jsonify(
        {
            "success": True,
            "id": result.id,
            "year": result.year,
            "moved": result.moved,
        }
    )


@expense_bp.route("/expense/<int:expense_id>/delete", methods=["POST"])
def delete_expense(expense_id: int) -> ResponseReturnValue:
    """Soft-delete an expense (undo with ``/expense/<id>/restore``).

    The JSON response carries what the UI needs for its Undo button: ``id``,
    ``type`` and ``restore_url``.
    """
    data: Any = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": gettext("Request body must be JSON")}), 400
    year = data.get("year")
    if not year:
        return jsonify({"error": gettext("Missing year.")}), 400
    try:
        year_int = _parse_year(year)
    except _BadRequest as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        if not expense_repo.delete_expense(year_int, expense_id):
            return jsonify({"error": gettext("Record not found.")}), 404
        return jsonify(
            {
                "success": True,
                "id": expense_id,
                "type": "expense",
                "restore_url": url_for(
                    "expense.restore_expense", expense_id=expense_id
                ),
            }
        )
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": gettext("An internal error has occurred!")}), 500


@expense_bp.route("/expense/<int:expense_id>/restore", methods=["POST"])
def restore_expense(expense_id: int) -> ResponseReturnValue:
    """Undo a delete: make a soft-deleted expense live again."""
    try:
        if not trash_repo.restore("expense", expense_id):
            return jsonify({"error": gettext("Record not found.")}), 404
        return jsonify({"success": True, "id": expense_id, "type": "expense"})
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": gettext("An internal error has occurred!")}), 500
