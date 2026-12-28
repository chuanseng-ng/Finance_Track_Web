"""Routes for managing per-category monthly budgets."""

from __future__ import annotations

import logging
import sqlite3
from typing import Any

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue

from repository import budgets as budget_repo
from repository import categories
from repository import trash as trash_repo
from setup.money import to_positive_cents
from setup.setup_db import validate_year

budget_bp = Blueprint("budget", __name__)

logger = logging.getLogger(__name__)


@budget_bp.route("/budgets", methods=["GET"])
def budgets_list() -> ResponseReturnValue:
    """Display all category budgets for the current year."""
    year = request.args.get("year")
    if not year:
        from datetime import datetime  # pylint: disable=import-outside-toplevel

        year = str(datetime.now().year)
    try:
        year_int = validate_year(year)
    except ValueError:
        flash("Invalid year.", "danger")
        return redirect(url_for("budget.budgets_list"))
    try:
        budgets = budget_repo.list_budgets(year_int)
        return render_template("budgets.html", budgets=budgets, year=year_int)
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500


@budget_bp.route("/budgets", methods=["POST"])
def upsert_budget() -> ResponseReturnValue:
    """Create or update a category budget (upsert by category)."""
    data: Any = request.get_json(silent=True)
    if data is None:
        return jsonify({"error": "Request body must be JSON"}), 400
    category = str(data.get("category") or "").strip()
    monthly_amount = data.get("monthly_amount")
    year = data.get("year")
    if not category or monthly_amount is None or not year:
        return jsonify(
            {"error": "Missing required fields: category, monthly_amount, year"}
        ), 400
    try:
        to_positive_cents(monthly_amount)
    except ValueError:
        return jsonify(
            {"error": "monthly_amount must be a number greater than zero."}
        ), 400
    try:
        year_int = validate_year(year)
        category = categories.canonical(category)
    except ValueError as exc:  # incl. InvalidEdit (unknown category)
        return jsonify({"error": str(exc)}), 400
    try:
        budget_repo.upsert_budget(year_int, category, monthly_amount)
        return jsonify({"success": True})
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500


@budget_bp.route("/budgets/<int:budget_id>/delete", methods=["POST"])
def delete_budget(budget_id: int) -> ResponseReturnValue:
    """Soft-delete a budget (undo with ``/budgets/<id>/restore``)."""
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
        if not budget_repo.delete_budget(year_int, budget_id):
            return jsonify({"error": "Budget not found."}), 404
        return jsonify(
            {
                "success": True,
                "id": budget_id,
                "type": "budget",
                "restore_url": url_for("budget.restore_budget", budget_id=budget_id),
            }
        )
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500


@budget_bp.route("/budgets/<int:budget_id>/restore", methods=["POST"])
def restore_budget(budget_id: int) -> ResponseReturnValue:
    """Undo a delete: make a soft-deleted budget live again."""
    try:
        if not trash_repo.restore("budget", budget_id):
            return jsonify({"error": "Budget not found."}), 404
        return jsonify({"success": True, "id": budget_id, "type": "budget"})
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": "An internal error has occurred!"}), 500
