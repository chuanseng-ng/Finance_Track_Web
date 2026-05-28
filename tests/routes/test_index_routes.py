"""This module contains the tests for the index_routes module."""

import sqlite3
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask
from flask_wtf import CSRFProtect

from routes.admin_routes import admin_bp
from routes.budget_routes import budget_bp
from routes.export_routes import export_bp
from routes.index_routes import index_bp


@pytest.fixture
def client():
    """Fixture to create a Flask test client."""
    app = Flask(__name__, template_folder="../../src/templates")
    app.secret_key = "test_secret_key"
    app.config["WTF_CSRF_ENABLED"] = False
    CSRFProtect(app)
    app.register_blueprint(index_bp)
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(budget_bp)
    app.register_blueprint(export_bp)
    with app.test_client() as client:  # pylint: disable=redefined-outer-name
        yield client


@patch("routes.index_routes.list_known_years")
@patch("routes.index_routes.get_multi_year_db")
@patch("routes.index_routes.get_db")
# pylint: disable=redefined-outer-name
def test_index_success(
    mock_get_db, mock_get_multi_year_db, mock_list_known_years, client
):
    """Test successful rendering of the index page."""
    # Single-year mock: expenses, categories, budgets
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor
    mock_cursor.fetchone.side_effect = [(100.0,)]
    mock_cursor.fetchall.side_effect = [[], []]

    # Multi-year mock: recurring + salary
    mock_list_known_years.return_value = [2026]
    mock_multi_conn = MagicMock()
    mock_multi_cursor = MagicMock()
    mock_multi_conn.cursor.return_value = mock_multi_cursor
    mock_multi_cursor.fetchone.side_effect = [(50.0,), (200.0,)]
    mock_ctx = MagicMock()
    mock_ctx.__enter__ = MagicMock(return_value=(mock_multi_conn, {2026: "main"}))
    mock_ctx.__exit__ = MagicMock(return_value=False)
    mock_get_multi_year_db.return_value = mock_ctx

    response = client.get("/")

    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if b"Expense Tracker" not in response.data:
        error_msg = (  # pragma: no cover
            f"Template not found in response data, got {response.data}"
        )
        raise AssertionError(error_msg)
    mock_get_db.assert_called_once()
    mock_get_multi_year_db.assert_called_once()


@patch("routes.index_routes.get_db")
# pylint: disable=redefined-outer-name
def test_index_error(mock_get_db, client):
    """Test error handling when a database error occurs."""
    mock_get_db.side_effect = sqlite3.DatabaseError("Mocked database error")

    response = client.get("/")

    if response.status_code != 500:
        error_msg = (
            f"Expected status code 500, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if response.json != {"error": "An internal error has occurred!"}:
        error_msg = f"Expected error message, got {response.json}"  # pragma: no cover
        raise AssertionError(error_msg)
    mock_get_db.assert_called_once()


# pylint: disable=redefined-outer-name
def test_upload_excel_get(client):
    """Test the GET request to the /upload_excel route."""
    response = client.get("/upload_excel")
    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if b"Upload Excel File" not in response.data:
        error_msg = (
            f"Upload page content not found, got {response.data}"  # pragma: no cover
        )
        raise AssertionError(error_msg)


@patch("routes.index_routes.update_database_from_excel")
# pylint: disable=redefined-outer-name
def test_upload_excel_post_success(mock_update_database, client):
    """Test the POST request to the /upload_excel route with valid data."""
    mock_update_database.return_value = None

    response = client.post(
        "/upload_excel",
        data={"excel_path": "mock_file.xlsx", "year": "2023"},
        follow_redirects=True,
    )

    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    mock_update_database.assert_called_once_with("mock_file.xlsx", 2023)


@patch("routes.index_routes.update_database_from_excel")
# pylint: disable=redefined-outer-name
def test_upload_excel_post_missing_data(mock_update_database, client):
    """Test the POST request to the /upload_excel route with missing data."""
    response = client.post(
        "/upload_excel",
        data={"excel_path": "", "year": ""},
        follow_redirects=True,
    )

    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    mock_update_database.assert_not_called()


@patch("routes.index_routes.update_database_from_excel")
# pylint: disable=redefined-outer-name
def test_upload_excel_post_exception(mock_update_database, client):
    """Test the POST request to the /upload_excel route when an exception occurs."""
    mock_update_database.side_effect = ValueError("Mock exception")

    response = client.post(
        "/upload_excel",
        data={"excel_path": "mock_file.xlsx", "year": "2023"},
        follow_redirects=True,
    )

    if response.status_code != 500:
        error_msg = (
            f"Expected status code 500, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if b"An internal error has occurred!" not in response.data:
        error_msg = f"Unexpected error message, got {response.data}"  # pragma: no cover
        raise AssertionError(error_msg)
    mock_update_database.assert_called_once_with("mock_file.xlsx", 2023)


# pylint: disable=redefined-outer-name
def test_upload_excel_post_invalid_year(client):
    """Test that an invalid year value returns a redirect (not a crash)."""
    response = client.post(
        "/upload_excel",
        data={"excel_path": "mock_file.xlsx", "year": "abc"},
        follow_redirects=True,
    )
    assert response.status_code == 200


# pylint: disable=redefined-outer-name
def test_upload_excel_post_out_of_range_year(client):
    """Test that a year outside 1000-9999 is rejected."""
    response = client.post(
        "/upload_excel",
        data={"excel_path": "mock_file.xlsx", "year": "99"},
        follow_redirects=True,
    )
    assert response.status_code == 200


# --- expenses_list tests ---


@patch("routes.index_routes.get_db")
@patch("routes.index_routes._query_filtered_expenses")
# pylint: disable=redefined-outer-name
def test_expenses_list_empty(mock_filter, mock_get_db, client):
    """Expense list renders with zero results."""
    mock_filter.return_value = (
        [],
        [
            "id",
            "date",
            "category",
            "item",
            "location",
            "price",
            "currency",
            "price_sgd",
        ],
    )
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchall.return_value = []
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    response = client.get("/expenses?year=2025")
    assert response.status_code == 200
    assert b"No expenses match" in response.data


@patch("routes.index_routes.get_db")
@patch("routes.index_routes._query_filtered_expenses")
# pylint: disable=redefined-outer-name
def test_expenses_list_with_rows(mock_filter, mock_get_db, client):
    """Expense list renders rows correctly."""
    rows = [(1, "2025-05-01", "Food", "Lunch", "Restaurant", 10.0, "SGD", 10.0)]
    cols = [
        "id",
        "date",
        "category",
        "item",
        "location",
        "price",
        "currency",
        "price_sgd",
    ]
    mock_filter.return_value = (rows, cols)
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchall.return_value = [("Food",)]
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    response = client.get("/expenses?year=2025")
    assert response.status_code == 200
    assert b"Lunch" in response.data


@patch("routes.index_routes.get_db")
@patch("routes.index_routes._query_filtered_expenses")
# pylint: disable=redefined-outer-name
def test_expenses_list_pagination(mock_filter, mock_get_db, client):
    """Expense list pages correctly for more than per_page rows."""
    rows = [
        (i, f"2025-05-{str(i).zfill(2)}", "Food", f"item{i}", "Place", 1.0, "SGD", 1.0)
        for i in range(1, 26)
    ]
    cols = [
        "id",
        "date",
        "category",
        "item",
        "location",
        "price",
        "currency",
        "price_sgd",
    ]
    mock_filter.return_value = (rows, cols)
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchall.return_value = []
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    response = client.get("/expenses?year=2025&page=2")
    assert response.status_code == 200
    assert b"item21" in response.data or b"item25" in response.data


# pylint: disable=redefined-outer-name
def test_expenses_list_invalid_year(client):
    """Invalid year redirects without crashing."""
    response = client.get("/expenses?year=abc", follow_redirects=True)
    assert response.status_code == 200
