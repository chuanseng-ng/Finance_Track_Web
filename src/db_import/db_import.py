"""This module contains the function to update the database from an Excel file."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime
from typing import Any

import pandas as pd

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


# pylint: disable=too-many-branches, too-many-locals
def update_database_from_excel(file_path: str, db_year: int) -> None:
    """
    Update the database with data from an Excel file.

    Args:
        file_path (str): Path to the Excel file.
        db_year (int): Year of the database to update.
    """
    with closing(get_db(db_year)) as conn:
        cursor = conn.cursor()

        excel_data = pd.ExcelFile(file_path)

        for sheet_name in excel_data.sheet_names:
            if not isinstance(sheet_name, str):
                continue
            if "Recurring" in sheet_name:
                recurring_data: pd.DataFrame = pd.read_excel(
                    excel_data, sheet_name="Recurring"
                )

                recurring_data.columns = recurring_data.iloc[0]
                recurring_data = recurring_data[1:]

                recurring_data["start_date"] = recurring_data.apply(  # type: ignore[call-overload]
                    merge_start_date, axis=1
                )
                recurring_data["end_date"] = recurring_data.apply(  # type: ignore[call-overload]
                    merge_end_date, axis=1
                )

                for _, row in recurring_data.iterrows():
                    cursor.execute(
                        """SELECT COUNT(*) FROM recurring_expenses WHERE
                    category = ? AND item = ? AND location = ?""",
                        (row["Category"], row["Item"], row["Location"]),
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
                                to_cents(abs(float(row["Price"]))),
                                "SGD",
                                to_cents(abs(float(row["Price"]))),
                            ),
                        )

            elif "Summary" not in sheet_name:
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
                    cursor.execute(
                        """SELECT COUNT(*) FROM expenses WHERE
                    category = ? AND item = ? AND location = ? AND date = ?""",
                        (row["Category"], row["Item"], row["Location"], row["Date"]),
                    )
                    if cursor.fetchone()[0] == 0:
                        if (
                            not (pd.isna(row["Remarks"]))
                            and row["Remarks"].split(" ")[0].isdigit()
                        ):
                            split_remarks = row["Remarks"].split(" ")
                            ori_price = abs(float(split_remarks[0]))
                            ori_currency = split_remarks[1]
                        elif pd.isna(row["Price"]):
                            ori_price = 0.0
                            ori_currency = "SGD"
                        else:
                            ori_price = row["Price"]
                            ori_currency = "SGD"
                        if pd.isna(row["Price"]):
                            fin_price = 0.0
                        else:
                            fin_price = abs(float(row["Price"]))
                        cursor.execute(
                            "INSERT INTO expenses"
                            " (date, category, item, location,"
                            " price, currency, price_sgd)"
                            " VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (
                                row["Date"],
                                row["Category"],
                                row["Item"],
                                row["Location"],
                                to_cents(ori_price),
                                ori_currency,
                                to_cents(fin_price),
                            ),
                        )

        conn.commit()
