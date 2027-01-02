"""Routes for managing per-category monthly budgets."""

from __future__ import annotations

import logging
import sqlite3
from datetime import date
from typing import Any

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue
from flask_babel import gettext, ngettext

from repository import budgets as budget_repo
from repository import categories
from repository import expenses as expense_repo
from repository import recurring as recurring_repo
from repository import trash as trash_repo
from routes.errors import error_page
from setup import clock
from setup.i18n import month_year
from setup.money import to_positive_cents
from setup.setup_db import MIN_YEAR, validate_year

budget_bp = Blueprint("budget", __name__)

logger = logging.getLogger(__name__)


def carry_over_budgets(year: int) -> None:
    """Start a new year with last year's budgets, and say so (once)."""
    if copied := budget_repo.carry_over(year):
        flash(
            ngettext(
                "Carried %(num)s budget over from %(year)s. "
                "You can change them on the Budgets page.",
                "Carried %(num)s budgets over from %(year)s. "
                "You can change them on the Budgets page.",
                copied,
                year=year - 1,
            ),
            "info",
        )


@budget_bp.route("/budgets", methods=["GET"])
def budgets_list() -> ResponseReturnValue:
    """Display the year's category budgets with each one's spend for a month.

    The month is this month for the current year, December for a past year
    and January for next year.
    """
    today = clock.today()
    year = request.args.get("year") or str(today.year)
    try:
        year_int = validate_year(year)
    except ValueError:
        flash(gettext("Invalid year."), "danger")
        return redirect(url_for("budget.budgets_list"))
    if year_int == today.year:
        month = today.month
    else:
        month = 12 if year_int < today.year else 1
    try:
        if year_int == today.year:
            carry_over_budgets(year_int)
        budgets = budget_repo.list_budgets(year_int)
        spent = dict(expense_repo.category_totals(year_int, month))
        for cat, amount in recurring_repo.month_totals(year_int, month).by_category:
            spent[cat] = spent.get(cat, 0) + amount
        return render_template(
            "budgets.html",
            budgets=budget_repo.progress(budgets, spent),
            year=year_int,
            month_label=month_year(date(year_int, month, 1)),
            prev_year=year_int - 1 if year_int > MIN_YEAR else None,
            next_year=year_int + 1 if year_int <= today.year else None,
        )
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return error_page(500)


@budget_bp.route("/budgets", methods=["POST"])
def upsert_budget() -> ResponseReturnValue:
    """Create or update a category budget (upsert by category)."""
    data: Any = request.get_json(silent=True)
    if data is None:
        return jsonify({"error": gettext("Request body must be JSON")}), 400
    category = str(data.get("category") or "").strip()
    monthly_amount = data.get("monthly_amount")
    year = data.get("year")
    if not category or monthly_amount is None or not year:
        return jsonify(
            {
                "error": gettext(
                    "Missing required fields: category, monthly_amount, year"
                )
            }
        ), 400
    try:
        to_positive_cents(monthly_amount)
    except ValueError:
        return jsonify(
            {"error": gettext("The monthly amount must be a number greater than zero.")}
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
        return jsonify({"error": gettext("An internal error has occurred!")}), 500


@budget_bp.route("/budgets/<int:budget_id>/delete", methods=["POST"])
def delete_budget(budget_id: int) -> ResponseReturnValue:
    """Soft-delete a budget (undo with ``/budgets/<id>/restore``)."""
    data: Any = request.get_json(silent=True)
    if data is None:
        return jsonify({"error": gettext("Request body must be JSON")}), 400
    year = data.get("year")
    if not year:
        return jsonify({"error": gettext("Missing year.")}), 400
    try:
        year_int = validate_year(year)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        if not budget_repo.delete_budget(year_int, budget_id):
            return jsonify({"error": gettext("Budget not found.")}), 404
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
        return jsonify({"error": gettext("An internal error has occurred!")}), 500


@budget_bp.route("/budgets/<int:budget_id>/restore", methods=["POST"])
def restore_budget(budget_id: int) -> ResponseReturnValue:
    """Undo a delete: make a soft-deleted budget live again."""
    try:
        if not trash_repo.restore("budget", budget_id):
            return jsonify({"error": gettext("Budget not found.")}), 404
        return jsonify({"success": True, "id": budget_id, "type": "budget"})
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return jsonify({"error": gettext("An internal error has occurred!")}), 500
