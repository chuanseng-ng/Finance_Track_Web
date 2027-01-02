"""The "Recently deleted" page: restore or permanently delete soft-deleted rows."""

from __future__ import annotations

import logging
import sqlite3

from flask import Blueprint, jsonify, render_template, url_for
from flask.typing import ResponseReturnValue
from flask_babel import gettext, lazy_gettext
from flask_babel.speaklater import LazyString

from repository import trash as trash_repo
from repository.common import deleted_at_iso
from routes.errors import error_page

trash_bp = Blueprint("trash", __name__)

logger = logging.getLogger(__name__)

KIND_LABELS: dict[str, LazyString] = {
    "expense": lazy_gettext("Expense"),
    "recurring": lazy_gettext("Recurring"),
    "budget": lazy_gettext("Budget"),
}


def restore_url(kind: str, item_id: int) -> str:
    """Return the restore URL of a row (the same one the Undo buttons use)."""
    if kind == "expense":
        return url_for("expense.restore_expense", expense_id=item_id)
    if kind == "recurring":
        return url_for("recurring.restore_recurring", rec_id=item_id)
    if kind == "budget":
        return url_for("budget.restore_budget", budget_id=item_id)
    raise ValueError(f"Unknown item type: {kind!r}")


def purge_expired_quietly() -> int:
    """Run :func:`repository.trash.purge_expired`, logging (not raising) errors.

    Used where a failed purge must not break the request (dashboard, startup).
    """
    try:
        removed = trash_repo.purge_expired()
    except sqlite3.Error:
        logger.exception("Purging expired soft-deleted rows failed")
        return 0
    if removed:
        logger.info(
            "Permanently deleted %d row(s) deleted more than %d days ago",
            removed,
            trash_repo.RETENTION_DAYS,
        )
    return removed


@trash_bp.route("/deleted", methods=["GET"])
def deleted_list() -> ResponseReturnValue:
    """List soft-deleted expenses, recurring expenses and budgets."""
    purge_expired_quietly()
    try:
        items = trash_repo.list_deleted()
    except sqlite3.DatabaseError:
        logger.exception("Exception occurred")
        return error_page(500)
    rows = [
        {
            "item": item,
            "label": KIND_LABELS[item.kind],
            "deleted_iso": deleted_at_iso(item.deleted_at),
            "restore_url": restore_url(item.kind, item.id),
            "purge_url": url_for("trash.purge_item", kind=item.kind, item_id=item.id),
        }
        for item in items
    ]
    return render_template(
        "deleted_list.html", rows=rows, retention_days=trash_repo.RETENTION_DAYS
    )


@trash_bp.route("/deleted/<kind>/<int:item_id>/purge", methods=["POST"])
def purge_item(kind: str, item_id: int) -> ResponseReturnValue:
    """Permanently delete one soft-deleted row (live rows are never touched)."""
    if kind not in trash_repo.KINDS:
        return jsonify({"error": gettext("Unknown item type.")}), 404
    try:
        if not trash_repo.purge(kind, item_id):
            return jsonify({"error": gettext("Record not found.")}), 404
        return jsonify({"success": True, "id": item_id, "type": kind})
    except sqlite3.DatabaseError:
        logger.exception("Exception occurred")
        return jsonify({"error": gettext("An internal error has occurred!")}), 500
