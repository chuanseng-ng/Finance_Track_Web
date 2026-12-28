"""This module contains unit tests for the db_import module."""

import io
import sqlite3
from datetime import datetime
from unittest.mock import patch

import pandas as pd
import pytest

from db_import.db_import import (
    merge_end_date,
    merge_start_date,
    month_name_to_int,
    to_iso_date,
    update_database_from_excel,
)
from setup.setup_db import get_db


def test_month_name_to_int():
    """Test the month_name_to_int function."""
    if month_name_to_int("Jan") != 1:
        error_msg = "January should be converted to 1"  # pragma: no cover
        raise AssertionError(error_msg)
    if month_name_to_int("Feb") != 2:
        error_msg = "February should be converted to 2"  # pragma: no cover
        raise AssertionError(error_msg)
    if month_name_to_int("Dec") != 12:
        error_msg = "December should be converted to 12"  # pragma: no cover
        raise AssertionError(error_msg)
    if month_name_to_int("Invalid") is not None:
        error_msg = "Invalid month name should return None"  # pragma: no cover
        raise AssertionError(error_msg)
    if month_name_to_int("") is not None:
        error_msg = "Empty string should return None"  # pragma: no cover
        raise AssertionError(error_msg)


def test_merge_start_date():
    """Test the merge_start_date function."""
    mock_row = {"Start Month": "Jan", "Start Year": "2023"}
    if merge_start_date(mock_row) != "2023-01-01":
        error_msg = "January should be converted to 2023-01-01"  # pragma: no cover
        raise AssertionError(error_msg)

    mock_row = {"Start Month": "-", "Start Year": "2023"}
    if merge_start_date(mock_row) != "2023-01-01":
        error_msg = "Missing month should default to 2023-01-01"  # pragma: no cover
        raise AssertionError(error_msg)

    mock_row = {"Start Month": "Invalid", "Start Year": "2023"}
    if merge_start_date(mock_row) is not None:
        error_msg = "Invalid month name should return None"  # pragma: no cover
        raise AssertionError(error_msg)


def test_merge_end_date():
    """Test the merge_end_date function."""
    mock_row = {"End Month": "Dec", "End Year": "2023"}
    if merge_end_date(mock_row) != "2023-12-01":
        error_msg = "December should be converted to 2023-12-01"  # pragma: no cover
        raise AssertionError(error_msg)

    mock_row = {"End Month": "-", "End Year": "2023"}
    if merge_end_date(mock_row) != "":
        error_msg = "Missing month should default to empty string"  # pragma: no cover
        raise AssertionError(error_msg)

    mock_row = {"End Month": "Invalid", "End Year": "2023"}
    if merge_end_date(mock_row) is not None:
        error_msg = "Invalid month name should return None"  # pragma: no cover
        raise AssertionError(error_msg)


@pytest.fixture
def mock_excel_file(tmp_path):
    """Fixture to create a mock Excel file."""
    recurring_data = {
        "Category": ["Category", "Personal", "Utilities", "Subscription"],
        "Item": ["Item", "Piano Lessons", "Electricity", "Streaming Service"],
        "Location": ["Location", "Music School", "Home", "Online"],
        "Price": ["Price", -125, -100, -50],
        "Start Month": ["Start Month", "-", "Jan", "Feb"],
        "Start Year": ["Start Year", "-", "2022", "2023"],
        "End Month": ["End Month", "Dec", "Mar", "-"],
        "End Year": ["End Year", "2024", "2023", "-"],
    }

    january_data = {
        "Date": [None, "Date", "2023-01-01", "2023-01-02", "2024-02-24"],
        "Category": [None, "Category", "Food", "Transport", "Entertainment"],
        "Item": [None, "Item", "Groceries", "Bus Fare", "Day Pass"],
        "Location": [None, "Location", "Supermarket", "City Bus", "Climbing Gym"],
        "Price": [None, "Price", 50, 20, 15],
        "Remarks": [None, "Remarks", None, "20 USD", None],
    }

    mock_file_path = tmp_path / "mock_file.xlsx"
    with pd.ExcelWriter(mock_file_path) as writer:
        pd.DataFrame(recurring_data).to_excel(
            writer, sheet_name="Recurring", index=False
        )
        pd.DataFrame(january_data).to_excel(writer, sheet_name="January", index=False)

    return mock_file_path


def _rows(sql):
    conn = get_db()
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def _excel_bytes(recurring=None, months=None):
    """Build an in-memory workbook in the legacy layout."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        if recurring is not None:
            pd.DataFrame(recurring).to_excel(
                writer, sheet_name="Recurring", index=False
            )
        for name, data in (months or {}).items():
            pd.DataFrame(data).to_excel(writer, sheet_name=name, index=False)
    buf.seek(0)
    return buf


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2023-01-05", "2023-01-05"),
        ("2023-01-05 00:00:00", "2023-01-05"),
        (pd.Timestamp("2023-01-05"), "2023-01-05"),
        (datetime(2023, 1, 5, 13, 30), "2023-01-05"),
        (None, None),
        (float("nan"), None),
        ("not a date", None),
    ],
)
def test_to_iso_date(value, expected):
    """Dates of any supported shape normalise to YYYY-MM-DD."""
    assert to_iso_date(value) == expected


# pylint: disable=redefined-outer-name
def test_import_from_file_object(tmp_db_dir, mock_excel_file):
    """A file-like object (as from an upload) is imported."""
    with open(mock_excel_file, "rb") as fh:
        update_database_from_excel(io.BytesIO(fh.read()))

    recurring = _rows(
        "SELECT category, item, location, ori_price, start_date, end_date"
        " FROM recurring_expenses ORDER BY id",
    )
    # Imported in start-date order. ori_price is the total over the months
    # (24 x 125 for the lessons), price_sgd the monthly amount, as for rows
    # added in the app.
    assert recurring == [
        ("Utilities", "Electricity", "Home", 150000, "2022-01-01", "2023-03-01"),
        (
            "Personal",
            "Piano Lessons",
            "Music School",
            300000,
            "2023-01-01",
            "2024-12-01",
        ),
        ("Subscription", "Streaming Service", "Online", 5000, "2023-02-01", ""),
    ]
    expenses = _rows(
        "SELECT date, item, price, currency, price_sgd FROM expenses ORDER BY id"
    )
    assert expenses == [
        ("2023-01-01", "Groceries", 5000, "SGD", 5000),
        ("2023-01-02", "Bus Fare", 2000, "USD", 2000),
        ("2024-02-24", "Day Pass", 1500, "SGD", 1500),
    ]


def test_import_from_path_still_supported(tmp_db_dir, mock_excel_file):
    """Passing a path keeps working for local scripts."""
    update_database_from_excel(str(mock_excel_file))
    assert len(_rows("SELECT id FROM expenses")) == 3


def test_reimport_is_idempotent(tmp_db_dir, mock_excel_file):
    """Importing the same workbook twice adds nothing the second time."""
    update_database_from_excel(mock_excel_file)
    update_database_from_excel(mock_excel_file)
    assert len(_rows("SELECT id FROM recurring_expenses")) == 3
    assert len(_rows("SELECT id FROM expenses")) == 3


def test_reimport_with_real_dates_is_idempotent(tmp_db_dir):
    """Timestamp cells are stored and deduped as YYYY-MM-DD text."""
    month = {
        "Date": [None, "Date", datetime(2023, 3, 4)],
        "Category": [None, "Category", "Food"],
        "Item": [None, "Item", "Dinner"],
        "Location": [None, "Location", "Hawker"],
        "Price": [None, "Price", 7.5],
        "Remarks": [None, "Remarks", None],
    }
    update_database_from_excel(_excel_bytes(months={"March": month}))
    update_database_from_excel(_excel_bytes(months={"March": month}))
    assert _rows("SELECT date, price_sgd FROM expenses") == [("2023-03-04", 750)]


def test_expense_dedupe_matches_legacy_datetime_text(tmp_db_dir, mock_excel_file):
    """Rows imported earlier as 'YYYY-MM-DD HH:MM:SS' are not duplicated."""
    conn = get_db()
    conn.execute(
        "INSERT INTO expenses (date, category, item, location, price, currency,"
        " price_sgd) VALUES ('2023-01-01 00:00:00', 'Food', 'Groceries',"
        " 'Supermarket', 5000, 'SGD', 5000)"
    )
    conn.commit()
    conn.close()
    update_database_from_excel(mock_excel_file)
    assert len(_rows("SELECT id FROM expenses WHERE item = 'Groceries'")) == 1


def test_expense_with_different_price_same_day_is_kept(tmp_db_dir):
    """Same day/item/location but a different price is a distinct purchase."""
    month = {
        "Date": [None, "Date", "2023-01-01", "2023-01-01"],
        "Category": [None, "Category", "Food", "Food"],
        "Item": [None, "Item", "Coffee", "Coffee"],
        "Location": [None, "Location", "Cafe", "Cafe"],
        "Price": [None, "Price", 3, 4],
        "Remarks": [None, "Remarks", None, None],
    }
    update_database_from_excel(_excel_bytes(months={"January": month}))
    assert len(_rows("SELECT id FROM expenses")) == 2


def test_recurring_price_change_is_imported(tmp_db_dir, mock_excel_file):
    """A changed price is a new row; the same price continuing extends the old one."""
    update_database_from_excel(mock_excel_file)
    changed = {
        "Category": ["Category", "Utilities", "Utilities"],
        "Item": ["Item", "Electricity", "Electricity"],
        "Location": ["Location", "Home", "Home"],
        "Price": ["Price", -120, -100],
        "Start Month": ["Start Month", "Jan", "Apr"],
        "Start Year": ["Start Year", "2022", "2023"],
        "End Month": ["End Month", "Mar", "-"],
        "End Year": ["End Year", "2023", "-"],
    }
    update_database_from_excel(_excel_bytes(recurring=changed))
    rows = _rows(
        "SELECT ori_price, price_sgd, start_date, end_date FROM recurring_expenses"
        " WHERE item = 'Electricity' ORDER BY id",
    )
    assert rows == [
        # Jan 2022 - Mar 2023, then from Apr 2023 at the same price: one row.
        (10000, 10000, "2022-01-01", ""),
        (180000, 12000, "2022-01-01", "2023-03-01"),
    ]


def test_import_rolls_back_on_error(tmp_db_dir, mock_excel_file):
    """A failure mid-import leaves the database untouched."""
    with patch(
        "db_import.db_import._import_expenses",
        side_effect=sqlite3.DatabaseError("boom"),
    ):
        with pytest.raises(sqlite3.DatabaseError):
            update_database_from_excel(mock_excel_file)
    assert _rows("SELECT id FROM recurring_expenses") == []
    assert _rows("SELECT id FROM expenses") == []


def test_reimport_brings_back_deleted_rows(tmp_db_dir, mock_excel_file):
    """Dedupe only considers live rows: a soft-deleted row is imported again."""
    update_database_from_excel(mock_excel_file)
    conn = get_db()
    conn.execute(
        "UPDATE expenses SET deleted_at = '2026-01-01 00:00:00' "
        "WHERE item = 'Groceries'"
    )
    conn.execute(
        "UPDATE recurring_expenses SET deleted_at = '2026-01-01 00:00:00' "
        "WHERE item = 'Electricity'"
    )
    conn.commit()
    conn.close()

    update_database_from_excel(mock_excel_file)

    assert _rows(
        "SELECT deleted_at IS NULL FROM expenses WHERE item = 'Groceries' ORDER BY id"
    ) == [(0,), (1,)]
    assert _rows(
        "SELECT deleted_at IS NULL FROM recurring_expenses "
        "WHERE item = 'Electricity' ORDER BY id"
    ) == [(0,), (1,)]
    # Rows that stayed live are still deduped.
    assert len(_rows("SELECT id FROM expenses WHERE item = 'Bus Fare'")) == 1


def test_import_adds_the_workbook_categories_to_the_list(tmp_db_dir, mock_excel_file):
    """Categories a workbook uses join the category list (income rows have none)."""
    update_database_from_excel(mock_excel_file)
    names = {r[0] for r in _rows("SELECT name FROM categories")}
    used = {r[0] for r in _rows("SELECT category FROM expenses")}
    used |= {r[0] for r in _rows("SELECT category FROM recurring_expenses")}
    assert used <= names
