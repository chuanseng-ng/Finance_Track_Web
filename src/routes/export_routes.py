"""Routes for exporting filtered expenses to CSV or XLSX."""

from __future__ import annotations

import csv
import io
import logging
import sqlite3
from collections.abc import Sequence
from typing import Any

import pandas as pd
from flask import Blueprint, Response, request
from flask.typing import ResponseReturnValue

from repository import expenses as expense_repo
from setup import clock
from setup.home_currency import home_currency

export_bp = Blueprint("export", __name__)

logger = logging.getLogger(__name__)

_SUPPORTED_FORMATS: frozenset[str] = frozenset({"csv", "xlsx"})

# Leading characters that make spreadsheet apps treat a cell as a formula.
_FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")


def neutralize_formula(value: Any) -> Any:
    """Prefix formula-leading text with ``'`` so spreadsheets show it as text.

    Only strings are touched; numbers (including negatives) pass through.
    """
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def _sanitize_rows(rows: Sequence[Sequence[Any]]) -> list[list[Any]]:
    return [[neutralize_formula(v) for v in row] for row in rows]


@export_bp.route("/export")
def export_expenses() -> ResponseReturnValue:
    """Download filtered expenses as CSV or XLSX."""
    year_str = request.args.get("year", str(clock.now().year))
    month = request.args.get("month", "")
    category = request.args.get("category", "")
    q = request.args.get("q", "")
    fmt = request.args.get("format", "csv").lower()

    if fmt not in _SUPPORTED_FORMATS:
        return Response(f"Unsupported format '{fmt}'. Use 'csv' or 'xlsx'.", status=400)

    if not (len(year_str) == 4 and year_str.isascii() and year_str.isdigit()):
        return Response("Invalid year parameter.", status=400)
    year_int = int(year_str)
    if year_int < 1000:
        return Response("Invalid year parameter.", status=400)

    month_int: int | None = None
    if month:
        if not (month.isascii() and month.isdigit() and len(month) <= 2):
            return Response("Invalid month parameter.", status=400)
        month_int = int(month)
        if not 1 <= month_int <= 12:
            return Response("Invalid month parameter.", status=400)

    try:
        rows, columns = expense_repo.filtered_expenses(
            year_int,
            month=f"{month_int:02d}" if month_int is not None else None,
            category=category or None,
            q=q or None,
        )

        month_tag = f"_{month_int:02d}" if month_int is not None else ""
        filename = f"expenses_{year_int}{month_tag}"
        safe_rows = _sanitize_rows(rows)
        # The column is named after the default home currency; name the real one.
        columns = [
            f"price_{home_currency().lower()}" if c == "price_sgd" else c
            for c in columns
        ]

        if fmt == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(columns)
            writer.writerows(safe_rows)
            return Response(
                buf.getvalue(),
                mimetype="text/csv",
                headers={"Content-Disposition": f"attachment; filename={filename}.csv"},
            )

        # xlsx
        df = pd.DataFrame(safe_rows, columns=columns)
        buf_bytes = io.BytesIO()
        df.to_excel(buf_bytes, index=False, engine="openpyxl")
        buf_bytes.seek(0)
        return Response(
            buf_bytes.read(),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename}.xlsx"},
        )

    except (ValueError, TypeError, sqlite3.DatabaseError):
        logger.exception("Exception occurred")
        return Response("An internal error has occurred.", status=500)
