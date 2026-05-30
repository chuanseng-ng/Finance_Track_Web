"""Routes for managing per-category monthly budgets."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from typing import Any

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue

from setup.money import from_cents, to_cents
from setup.setup_db import get_db

budget_bp = Blueprint("budget", __name__)


@budget_bp.route("/budgets", methods=["GET"])
def budgets_list() -> ResponseReturnValue:
    """Display all category budgets for the current year."""
    year = request.args.get("year")
    if not year:
        from datetime import datetime  # pylint: disable=import-outside-toplevel

        year = str(datetime.now().year)
    try:
        year_int = int(year)
        if year_int < 1000 or year_int > 9999:
            raise ValueError
    except (TypeError, ValueError):
        flash("Invalid year.", "danger")
        return redirect(url_for("budget.budgets_list"))
    try:
        with closing(get_db(year_int)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, category, monthly_amount FROM budgets ORDER BY category"
            )
            budgets = [
                (bid, bcat, from_cents(bamt)) for bid, bcat, bamt in cursor.fetchall()
            ]
        return render_template("budgets.html", budgets=budgets, year=year_int)
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500


@budget_bp.route("/budgets", methods=["POST"])
def upsert_budget() -> ResponseReturnValue:
    """Create or update a category budget (upsert by category)."""
    data: Any = request.get_json(silent=True)
    if data is None:
        return jsonify({"error": "Request body must be JSON"}), 400
    category = data.get("category", "").strip()
    monthly_amount = data.get("monthly_amount")
    year = data.get("year")
    if not category or monthly_amount is None or not year:
        return jsonify(
            {"error": "Missing required fields: category, monthly_amount, year"}
        ), 400
    try:
        amount_float = float(monthly_amount)
        year_int = int(year)
        if year_int < 1000 or year_int > 9999:
            raise ValueError
        with closing(get_db(year_int)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO budgets (category, monthly_amount) VALUES (?, ?) "
                "ON CONFLICT(category) DO UPDATE "
                "SET monthly_amount = excluded.monthly_amount",
                (category, to_cents(amount_float)),
            )
            conn.commit()
        return jsonify({"success": True})
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500


@budget_bp.route("/budgets/<int:budget_id>/delete", methods=["POST"])
def delete_budget(budget_id: int) -> ResponseReturnValue:
    """Delete a budget entry."""
    data: Any = request.get_json(silent=True)
    if data is None:
        return jsonify({"error": "Request body must be JSON"}), 400
    year = data.get("year")
    if not year:
        return jsonify({"error": "Missing year."}), 400
    try:
        year_int = int(year)
        with closing(get_db(year_int)) as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM budgets WHERE id = ?", (budget_id,))
            if cursor.rowcount == 0:
                return jsonify({"error": "Budget not found."}), 404
            conn.commit()
        return jsonify({"success": True})
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500
