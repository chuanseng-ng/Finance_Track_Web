"""Routes for exporting filtered expenses to CSV or XLSX."""

from __future__ import annotations

import csv
import io
import logging
import sqlite3
from datetime import datetime

import pandas as pd
from flask import Blueprint, Response, request
from flask.typing import ResponseReturnValue

from routes.expense_routes import _query_filtered_expenses

export_bp = Blueprint("export", __name__)

_SUPPORTED_FORMATS: frozenset[str] = frozenset({"csv", "xlsx"})


@export_bp.route("/export")
def export_expenses() -> ResponseReturnValue:
    """Download filtered expenses as CSV or XLSX."""
    year_str = request.args.get("year", str(datetime.now().year))
    month = request.args.get("month", "")
    category = request.args.get("category", "")
    q = request.args.get("q", "")
    fmt = request.args.get("format", "csv").lower()

    if fmt not in _SUPPORTED_FORMATS:
        return Response(f"Unsupported format '{fmt}'. Use 'csv' or 'xlsx'.", status=400)

    try:
        year_int = int(year_str)
        if year_int < 1000 or year_int > 9999:
            raise ValueError
    except (TypeError, ValueError):
        return Response("Invalid year parameter.", status=400)

    try:
        rows, columns = _query_filtered_expenses(
            year_int,
            month=month or None,
            category=category or None,
            q=q or None,
        )

        month_tag = f"_{month.zfill(2)}" if month else ""
        filename = f"expenses_{year_int}{month_tag}"

        if fmt == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(columns)
            writer.writerows(rows)
            return Response(
                buf.getvalue(),
                mimetype="text/csv",
                headers={"Content-Disposition": f"attachment; filename={filename}.csv"},
            )

        # xlsx
        df = pd.DataFrame(rows, columns=columns)
        buf_bytes = io.BytesIO()
        df.to_excel(buf_bytes, index=False, engine="openpyxl")
        buf_bytes.seek(0)
        return Response(
            buf_bytes.read(),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename}.xlsx"},
        )

    except (ValueError, TypeError, sqlite3.DatabaseError):
        logging.error("Exception occurred", exc_info=True)
        return Response("An internal error has occurred.", status=500)
