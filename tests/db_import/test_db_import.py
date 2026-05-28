"""This module contains unit tests for the db_import module."""

from unittest.mock import MagicMock, call, patch

import pandas as pd
import pytest

from db_import.db_import import (
    merge_end_date,
    merge_start_date,
    month_name_to_int,
    update_database_from_excel,
)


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
        "Price": ["Price", 125, 100, 50],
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
        "Price": [None, "Price", 50, 20, None],
        "Remarks": [None, "Remarks", None, "20 USD", None],
    }

    mock_file_path = tmp_path / "mock_file.xlsx"
    with pd.ExcelWriter(mock_file_path) as writer:
        pd.DataFrame(recurring_data).to_excel(
            writer, sheet_name="Recurring", index=False
        )
        pd.DataFrame(january_data).to_excel(writer, sheet_name="January", index=False)

    return mock_file_path


@patch("db_import.db_import.get_db")
# pylint: disable=redefined-outer-name
def test_update_database_from_excel_recurring(mock_get_db, mock_excel_file):
    """Test updating the database with the Recurring sheet."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    update_database_from_excel(mock_excel_file, 2023)

    expected_calls = [
        call(
            """SELECT COUNT(*) FROM recurring_expenses WHERE
                    category = ? AND item = ? AND location = ?""",
            ("Personal", "Piano Lessons", "Music School"),
        ),
        call(
            """SELECT COUNT(*) FROM recurring_expenses WHERE
                    category = ? AND item = ? AND location = ?""",
            ("Utilities", "Electricity", "Home"),
        ),
        call(
            """SELECT COUNT(*) FROM recurring_expenses WHERE
                    category = ? AND item = ? AND location = ?""",
            ("Subscription", "Streaming Service", "Online"),
        ),
    ]

    mock_get_db.assert_called_once_with(2023)
    mock_cursor.execute.assert_has_calls(expected_calls, any_order=True)
    mock_conn.commit.assert_called_once()
    mock_conn.close.assert_called_once()


@patch("db_import.db_import.get_db")
# pylint: disable=redefined-outer-name
def test_update_database_from_excel_monthly(mock_get_db, mock_excel_file):
    """Test updating the database with monthly sheets."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    mock_cursor.fetchone.return_value = [0]

    update_database_from_excel(mock_excel_file, 2023)
    for test_call in mock_cursor.execute.mock_calls:
        print(test_call)
    expected_calls = [
        call(
            """SELECT COUNT(*) FROM expenses WHERE
                    category = ? AND item = ? AND location = ? AND date = ?""",
            ("Food", "Groceries", "Supermarket", "2023-01-01"),
        ),
        call(
            """SELECT COUNT(*) FROM expenses WHERE
                    category = ? AND item = ? AND location = ? AND date = ?""",
            ("Transport", "Bus Fare", "City Bus", "2023-01-02"),
        ),
    ]

    mock_cursor.execute.assert_has_calls(expected_calls, any_order=True)
    mock_conn.commit.assert_called_once()
    mock_conn.close.assert_called_once()
