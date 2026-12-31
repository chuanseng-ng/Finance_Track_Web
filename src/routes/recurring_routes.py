"""This module contains the routes for recurring expenses (add/list/edit/delete)."""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from typing import Any

from flask import Blueprint, jsonify, render_template, request, url_for
from flask.typing import ResponseReturnValue

from repository import ConversionFailed, InvalidEdit, RecordNotFound, categories
from repository import recurring as recurring_repo
from repository import trash as trash_repo
from repository.common import check_text_length
from setup import clock, setup_stg
from setup.money import to_positive_cents
from setup.setup_db import validate_year

recurring_bp = Blueprint("recurring", __name__)

logger = logging.getLogger(__name__)

_REQUIRED_FIELDS = ["start_date", "category", "item", "location", "price", "currency"]

# Fields editable on an existing recurring expense. start_date is immutable: its
# year is the row's year in edit/delete requests (and amortization depends on it).
_EDIT_FIELDS = ["category", "item", "location", "price", "currency"]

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
        validate_year(start_date[:4])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        to_positive_cents(data["price"])
    except ValueError:
        return jsonify({"error": _PRICE_ERROR}), 400
    try:
        check_text_length(item=data["item"], location=data["location"])
        category = categories.canonical(data["category"])
    except InvalidEdit as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        price_sgd = setup_stg.to_sgd(data["price"], data["currency"])
        if price_sgd is None:
            return jsonify({"error": str(ConversionFailed(data["currency"]))}), 502
        recurring_repo.add_recurring(
            start_date=start_date,
            end_date=end_date,
            category=category,
            item=data["item"],
            location=data["location"],
            ori_price=data["price"],
            currency=data["currency"],
            monthly_sgd=_compute_monthly_sgd(float(price_sgd), start_date, end_date),
        )
        return jsonify({"message": "Recurring expense added successfully"})
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500


@recurring_bp.route("/recurring", methods=["GET"])
def recurring_list() -> ResponseReturnValue:
    """Render the recurring expenses page (all years).

    Rows that ended before today are hidden unless ``?show=all``.
    """
    today = clock.today().isoformat()
    show_all = request.args.get("show") == "all"
    rows: list[Any] = recurring_repo.list_recurring(None if show_all else today)
    return render_template(
        "recurring_list.html",
        rows=rows,
        show_all=show_all,
        ended_count=recurring_repo.count_ended(today),
    )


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
        to_positive_cents(data["price"])
    except ValueError:
        return jsonify({"error": _PRICE_ERROR}), 400

    try:
        # start_date is immutable (see _EDIT_FIELDS).
        start_date = recurring_repo.get_start_date(year_int, rec_id)
        category = categories.canonical(data["category"])
        date_error = _validate_dates(start_date, end_date)
        if date_error:
            return jsonify({"error": date_error}), 400
        end_date = _normalize_date(end_date)
        price_sgd = setup_stg.to_sgd(data["price"], data["currency"])
        if price_sgd is None:
            return jsonify({"error": str(ConversionFailed(data["currency"]))}), 502
        updated = recurring_repo.update_recurring(
            year_int,
            rec_id,
            end_date=end_date,
            category=category,
            item=data["item"],
            location=data["location"],
            ori_price=data["price"],
            currency=data["currency"],
            monthly_sgd=_compute_monthly_sgd(float(price_sgd), start_date, end_date),
        )
        if not updated:
            return jsonify({"error": "Record not found."}), 404
        return jsonify({"success": True})
    except RecordNotFound:
        return jsonify({"error": "Record not found."}), 404
    except InvalidEdit as exc:  # unknown category
        return jsonify({"error": str(exc)}), 400
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500


@recurring_bp.route("/recurring/<int:rec_id>/delete", methods=["POST"])
def delete_recurring(rec_id: int) -> ResponseReturnValue:
    """Soft-delete a recurring expense (undo with ``/recurring/<id>/restore``)."""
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
    try:
        if not recurring_repo.delete_recurring(year_int, rec_id):
            return jsonify({"error": "Record not found."}), 404
        return jsonify(
            {
                "success": True,
                "id": rec_id,
                "type": "recurring",
                "restore_url": url_for("recurring.restore_recurring", rec_id=rec_id),
            }
        )
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500


@recurring_bp.route("/recurring/<int:rec_id>/restore", methods=["POST"])
def restore_recurring(rec_id: int) -> ResponseReturnValue:
    """Undo a delete: make a soft-deleted recurring expense live again."""
    try:
        if not trash_repo.restore("recurring", rec_id):
            return jsonify({"error": "Record not found."}), 404
        return jsonify({"success": True, "id": rec_id, "type": "recurring"})
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500
