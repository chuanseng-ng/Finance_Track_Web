"""This module contains the routes for add_expense."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Any

from flask import Blueprint, jsonify, request
from flask.typing import ResponseReturnValue

from setup import setup_stg
from setup.money import from_cents, rows_money_to_dollars, to_cents, to_positive_cents
from setup.setup_db import db_exists, get_db, month_filter, read_db, validate_year

expense_bp = Blueprint("expense", __name__)

logging.basicConfig(level=logging.ERROR)

_REQUIRED_FIELDS = ["date", "category", "item", "location", "price", "currency"]

# Columns a client may edit. price_sgd is derived (re-converted whenever price
# or currency changes) and is deliberately not editable.
_ALLOWED_EDIT_COLUMNS: dict[str, str] = {
    "date": "date",
    "category": "category",
    "item": "item",
    "location": "location",
    "price": "price",
    "currency": "currency",
}

_TEXT_COLUMNS = ("category", "item", "location")

_CONVERSION_ERROR = (
    "Currency conversion failed for '{currency}'. "
    "Check the currency code or try again later."
)


class _BadRequest(ValueError):
    """Client error carrying the message to return with a 400."""


def _parse_date(value: Any) -> datetime:
    """Parse a YYYY-MM-DD date string or raise _BadRequest."""
    try:
        return datetime.strptime(str(value), "%Y-%m-%d")
    except (TypeError, ValueError):
        raise _BadRequest("Invalid date; expected YYYY-MM-DD.") from None


def _parse_year(value: Any) -> int:
    """validate_year() that raises _BadRequest."""
    try:
        return validate_year(value)
    except ValueError as exc:
        raise _BadRequest(str(exc)) from None


def _parse_price(value: Any) -> int:
    """Return a positive price in cents or raise _BadRequest."""
    try:
        return to_positive_cents(value)
    except ValueError:
        raise _BadRequest("Price must be a number greater than zero.") from None


def _query_filtered_expenses(
    year: int,
    month: str | None = None,
    category: str | None = None,
    q: str | None = None,
) -> tuple[list[Any], list[str]]:
    """Return (rows, columns) for expenses in year with optional filters.

    Read-only: a missing year file yields no rows and is not created.
    """
    with read_db(year) as conn:
        cursor = conn.cursor()
        if month:
            cond, value = month_filter(year, month)
            conditions = [cond]
            params: list[str] = [value]
        else:
            conditions = ["strftime('%Y', date) = ?"]
            params = [str(year)]
        if category:
            conditions.append("category = ?")
            params.append(category)
        if q:
            escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like_val = f"%{escaped}%"
            conditions.append(
                "(item LIKE ? ESCAPE '\\' OR location LIKE ? ESCAPE '\\')"
            )
            params.extend([like_val, like_val])
        where = " AND ".join(conditions)
        cursor.execute(
            f"SELECT * FROM expenses WHERE {where} ORDER BY date DESC",
            params,
        )
        assert cursor.description is not None
        columns = [desc[0] for desc in cursor.description]
        rows = rows_money_to_dollars(cursor.fetchall(), columns)
    return rows, columns


@expense_bp.route("/add_expense", methods=["POST"])
def add_expense() -> ResponseReturnValue:
    """Function to add an expense to the database"""
    data: Any = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    missing = [f for f in _REQUIRED_FIELDS if f not in data]
    if missing:
        return jsonify({"error": f"Missing fields: {', '.join(missing)}"}), 400

    if not setup_stg.is_supported_currency(data["currency"]):
        return jsonify({"error": f"Unsupported currency code: {data['currency']}"}), 400

    try:
        expense_date = _parse_date(data["date"])
        year = _parse_year(expense_date.year)
        price_cents = _parse_price(data["price"])
    except _BadRequest as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        price_sgd = setup_stg.to_sgd(data["price"], data["currency"])
        if price_sgd is None:
            return jsonify(
                {"error": _CONVERSION_ERROR.format(currency=data["currency"])}
            ), 502
        with closing(get_db(year)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """INSERT INTO expenses (date, category, item, location, price,
                        currency, price_sgd) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    expense_date.strftime("%Y-%m-%d"),
                    data["category"],
                    data["item"],
                    data["location"],
                    price_cents,
                    data["currency"],
                    to_cents(price_sgd),
                ),
            )
            conn.commit()
        return jsonify({"message": "Expense added successfully"})
    except (KeyError, ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500


def _edit_fields(data: dict[str, Any]) -> dict[str, Any]:
    """Return the requested edits as {column: value}, validating column names.

    Accepts either ``{"fields": {...}}`` (preferred: one atomic edit) or the
    legacy single-field ``{"column": ..., "value": ...}`` form.
    """
    fields = data.get("fields")
    if fields is None:
        fields = {data.get("column"): data.get("value")}
    if not isinstance(fields, dict) or not fields:
        raise _BadRequest("Nothing to edit.")
    for column in fields:
        if column == "price_sgd":
            raise _BadRequest(
                "price_sgd is derived from price and currency and cannot be edited."
            )
        if column not in _ALLOWED_EDIT_COLUMNS:
            raise _BadRequest("Invalid column name.")
    return fields


@expense_bp.route("/expense/<int:expense_id>/edit", methods=["POST"])
def edit_expense(expense_id: int) -> ResponseReturnValue:
    """Edit an expense, keeping price_sgd consistent and the row in the right file.

    - Changing price or currency re-runs conversion and updates price, currency
      and price_sgd together.
    - Changing the date into another year moves the row to that year's DB file
      (see :func:`_move_expense`). The response carries the row's (possibly new)
      ``id`` and ``year``.
    """
    data: Any = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    if not data.get("year"):
        return jsonify({"error": "Missing year."}), 400
    try:
        fields = _edit_fields(data)
        year = _parse_year(data["year"])
    except _BadRequest as exc:
        return jsonify({"error": str(exc)}), 400
    if not db_exists(year):
        return jsonify({"error": "Record not found."}), 404

    try:
        with closing(get_db(year)) as conn:
            row = conn.execute(
                "SELECT date, category, item, location, price, currency, price_sgd "
                "FROM expenses WHERE id = ?",
                (expense_id,),
            ).fetchone()
        if row is None:
            return jsonify({"error": "Record not found."}), 404
        current = dict(
            zip(
                (
                    "date",
                    "category",
                    "item",
                    "location",
                    "price",
                    "currency",
                    "price_sgd",
                ),
                row,
            )
        )

        try:
            new = dict(current)
            for column in _TEXT_COLUMNS:
                if column in fields:
                    new[column] = str(fields[column] or "").strip()
            if "date" in fields:
                new_date = _parse_date(fields["date"])
                new["date"] = new_date.strftime("%Y-%m-%d")
                target_year = _parse_year(new_date.year)
            else:
                target_year = year
            if "currency" in fields:
                currency = str(fields["currency"] or "").strip()
                if not setup_stg.is_supported_currency(currency):
                    raise _BadRequest(f"Unsupported currency code: {currency}")
                new["currency"] = currency
            if "price" in fields:
                new["price"] = _parse_price(fields["price"])
        except _BadRequest as exc:
            return jsonify({"error": str(exc)}), 400

        if new["price"] != current["price"] or new["currency"] != current["currency"]:
            price_sgd = setup_stg.to_sgd(from_cents(new["price"]), new["currency"])
            if price_sgd is None:
                return jsonify(
                    {"error": _CONVERSION_ERROR.format(currency=new["currency"])}
                ), 502
            new["price_sgd"] = to_cents(price_sgd)

        if target_year == year:
            with closing(get_db(year)) as conn:
                conn.execute(
                    "UPDATE expenses SET date = ?, category = ?, item = ?, "
                    "location = ?, price = ?, currency = ?, price_sgd = ? "
                    "WHERE id = ?",
                    (*_values(new), expense_id),
                )
                conn.commit()
            return jsonify(
                {"success": True, "id": expense_id, "year": year, "moved": False}
            )

        new_id = _move_expense(expense_id, year, target_year, new)
        return jsonify(
            {"success": True, "id": new_id, "year": target_year, "moved": True}
        )
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500


def _values(row: dict[str, Any]) -> tuple[Any, ...]:
    """Return an expense dict's values in INSERT/UPDATE column order."""
    return (
        row["date"],
        row["category"],
        row["item"],
        row["location"],
        row["price"],
        row["currency"],
        row["price_sgd"],
    )


def _move_expense(
    expense_id: int, source_year: int, target_year: int, row: dict[str, Any]
) -> int:
    """Move an expense into another year's DB file and return its new id.

    SQLite cannot make one transaction atomic across two WAL-mode files (even
    with ATTACH, each file commits independently), so the move is ordered to
    fail safe: insert into the target and commit *first*, then delete from the
    source. A crash between the two steps leaves a duplicate (visible, easy to
    remove) rather than losing the expense. If the source delete fails, the
    target insert is rolled back so the edit is all-or-nothing in practice.
    """
    with closing(get_db(target_year)) as target:
        cursor = target.execute(
            "INSERT INTO expenses (date, category, item, location, price, "
            "currency, price_sgd) VALUES (?, ?, ?, ?, ?, ?, ?)",
            _values(row),
        )
        new_id = cursor.lastrowid
        target.commit()
    assert new_id is not None
    try:
        with closing(get_db(source_year)) as source:
            source.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
            source.commit()
    except sqlite3.DatabaseError:
        with closing(get_db(target_year)) as target:
            target.execute("DELETE FROM expenses WHERE id = ?", (new_id,))
            target.commit()
        raise
    return new_id


@expense_bp.route("/expense/<int:expense_id>/delete", methods=["POST"])
def delete_expense(expense_id: int) -> ResponseReturnValue:
    """Delete an expense record."""
    data: Any = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    year = data.get("year")
    if not year:
        return jsonify({"error": "Missing year."}), 400
    try:
        year_int = _parse_year(year)
    except _BadRequest as exc:
        return jsonify({"error": str(exc)}), 400
    if not db_exists(year_int):
        return jsonify({"error": "Record not found."}), 404
    try:
        with closing(get_db(year_int)) as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
            if cursor.rowcount == 0:
                return jsonify({"error": "Record not found."}), 404
            conn.commit()
        return jsonify({"success": True})
    except (ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return jsonify({"error": "An internal error has occurred!"}), 500
