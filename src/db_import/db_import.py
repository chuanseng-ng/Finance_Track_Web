"""This module contains the function to update the database from an Excel file."""

from __future__ import annotations

import os
from contextlib import closing
from datetime import date, datetime
from typing import IO, Any

import pandas as pd

from repository.common import LIVE
from setup.money import to_cents
from setup.setup_db import get_db


def month_name_to_int(month_name: str) -> int | None:
    """Convert a month name (e.g., 'Jan') to its corresponding integer (e.g., 1)."""
    try:
        return datetime.strptime(month_name, "%b").month
    except ValueError:
        return None


def merge_start_date(row: Any) -> str | None:
    """Merge 'Start Month' and 'Start Year' into 'Start Date'."""
    try:
        if row["Start Month"] == "-":
            return "2023-01-01"
        month_int = month_name_to_int(row["Start Month"])
        return f"{int(row['Start Year'])}-{month_int:02d}-01"
    except (ValueError, TypeError, KeyError):
        return None


def merge_end_date(row: Any) -> str | None:
    """Merge 'End Month' and 'End Year' into 'End Date'; return '' when no end date."""
    try:
        if row["End Month"] == "-":
            return ""
        month_int = month_name_to_int(row["End Month"])
        return f"{int(row['End Year'])}-{month_int:02d}-01"
    except (ValueError, TypeError, KeyError):
        return None


def to_iso_date(value: Any) -> str | None:
    """Normalise an Excel date cell (Timestamp, datetime or text) to YYYY-MM-DD.

    Returns None for blank or unparseable cells.
    """
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    try:
        if pd.isna(value):
            return None
        parsed = pd.Timestamp(str(value).strip())
    except (ValueError, TypeError):
        return None
    if pd.isna(parsed):
        return None
    return str(parsed.strftime("%Y-%m-%d"))


ExcelSource = str | os.PathLike[str] | IO[bytes]


# pylint: disable=too-many-branches, too-many-locals, too-many-statements
def update_database_from_excel(source: ExcelSource) -> None:
    """
    Update the database with data from an Excel workbook.

    The whole import runs in one transaction: any error rolls back every row
    inserted so far and is re-raised.

    Dedupe rules (rows already present are skipped):
    - recurring: category, item, location, price and start_date;
    - expenses: date (as YYYY-MM-DD), category, item, location and SGD price.
      Two genuinely identical same-day purchases therefore collapse into one.
    Only live rows count: a row that was deleted (and sits in "Recently
    deleted") does not block its re-import, so importing a workbook always
    makes its rows visible again, whether or not the deleted copy has been
    purged yet. (Restore the deleted copy instead to keep its id.)

    Args:
        source: An uploaded file object (preferred) or a path to the workbook.
    """
    # Context managers close the workbook (a path is opened by pandas) and
    # the connection even when the import fails.
    with (
        pd.ExcelFile(source, engine="openpyxl") as excel_data,
        closing(get_db()) as conn,
    ):
        try:
            _import_sheets(conn.cursor(), excel_data)
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def _import_sheets(cursor: Any, excel_data: pd.ExcelFile) -> None:
    """Insert rows from every relevant sheet using *cursor* (no commit)."""
    for sheet_name in excel_data.sheet_names:
        if not isinstance(sheet_name, str):
            continue
        if "Recurring" in sheet_name:
            _import_recurring(cursor, excel_data)
        elif "Summary" not in sheet_name:
            _import_month(cursor, excel_data, sheet_name)


def _import_recurring(cursor: Any, excel_data: pd.ExcelFile) -> None:
    """Import the Recurring sheet, skipping rows that already exist."""
    recurring_data: pd.DataFrame = pd.read_excel(excel_data, sheet_name="Recurring")

    recurring_data.columns = recurring_data.iloc[0]
    recurring_data = recurring_data[1:]

    recurring_data["start_date"] = recurring_data.apply(  # type: ignore[call-overload]
        merge_start_date, axis=1
    )
    recurring_data["end_date"] = recurring_data.apply(  # type: ignore[call-overload]
        merge_end_date, axis=1
    )

    for _, row in recurring_data.iterrows():
        price_cents = to_cents(abs(float(row["Price"])))
        cursor.execute(
            "SELECT COUNT(*) FROM recurring_expenses WHERE"
            " category = ? AND item = ? AND location = ?"
            " AND ori_price = ? AND start_date = ?"
            f" AND {LIVE}",
            (
                row["Category"],
                row["Item"],
                row["Location"],
                price_cents,
                row["start_date"],
            ),
        )
        if cursor.fetchone()[0] == 0:
            cursor.execute(
                "INSERT INTO recurring_expenses"
                " (start_date, end_date, category, item, location,"
                " ori_price, currency, price_sgd)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    row["start_date"],
                    row["end_date"],
                    row["Category"],
                    row["Item"],
                    row["Location"],
                    price_cents,
                    "SGD",
                    price_cents,
                ),
            )


def _import_month(cursor: Any, excel_data: pd.ExcelFile, sheet_name: str) -> None:
    """Import one per-month sheet, skipping rows that already exist."""
    month_data: pd.DataFrame = pd.read_excel(
        excel_data, sheet_name=sheet_name, header=None
    )

    real_row_idx = 0

    for row_idx, row in month_data.iterrows():
        if pd.isna(row.iloc[1]):
            real_row_idx = int(row_idx) + 1  # type: ignore[call-overload]
            break

    new_month_data = month_data.iloc[real_row_idx:]
    new_month_data.columns = month_data.iloc[real_row_idx]
    new_month_data = new_month_data.iloc[1:]

    for _, row in new_month_data.iterrows():
        if not pd.isna(row["Remarks"]) and str(row["Remarks"]).split(" ")[0].isdigit():
            split_remarks = str(row["Remarks"]).split(" ")
            ori_price = abs(float(split_remarks[0]))
            ori_currency = split_remarks[1]
        elif pd.isna(row["Price"]):
            ori_price = 0.0
            ori_currency = "SGD"
        else:
            ori_price = row["Price"]
            ori_currency = "SGD"
        fin_price = 0.0 if pd.isna(row["Price"]) else abs(float(row["Price"]))
        iso_date = to_iso_date(row["Date"])
        price_sgd_cents = to_cents(fin_price)

        # substr() also matches legacy rows stored as 'YYYY-MM-DD HH:MM:SS'.
        cursor.execute(
            "SELECT COUNT(*) FROM expenses WHERE"
            " category = ? AND item = ? AND location = ?"
            " AND substr(date, 1, 10) = ? AND price_sgd = ?"
            f" AND {LIVE}",
            (row["Category"], row["Item"], row["Location"], iso_date, price_sgd_cents),
        )
        if cursor.fetchone()[0] == 0:
            cursor.execute(
                "INSERT INTO expenses"
                " (date, category, item, location,"
                " price, currency, price_sgd)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    iso_date,
                    row["Category"],
                    row["Item"],
                    row["Location"],
                    to_cents(ori_price),
                    ori_currency,
                    price_sgd_cents,
                ),
            )
