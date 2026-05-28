"""This module contains the tests for the index_routes module."""

import sqlite3
from unittest.mock import patch, MagicMock
import pytest
from flask import Flask
from flask_wtf import CSRFProtect
from routes.index_routes import index_bp
from routes.admin_routes import admin_bp


@pytest.fixture
def client():
    """Fixture to create a Flask test client."""
    app = Flask(__name__, template_folder="../../src/templates")
    app.secret_key = "test_secret_key"
    app.config["WTF_CSRF_ENABLED"] = False
    CSRFProtect(app)
    app.register_blueprint(index_bp)
    app.register_blueprint(admin_bp, url_prefix="/admin")
    with app.test_client() as client:  # pylint: disable=redefined-outer-name
        yield client


@patch("routes.index_routes.get_db")
# pylint: disable=redefined-outer-name
def test_index_success(mock_get_db, client):
    """Test successful rendering of the index page."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    mock_cursor.fetchone.side_effect = [
        (100.0,),
        (50.0,),
        (200.0,),
    ]

    response = client.get("/")

    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if b"Expense Tracker" not in response.data:
        error_msg = f"Template not found in response data, got {response.data}"  # pragma: no cover
        raise AssertionError(error_msg)
    mock_get_db.assert_called_once()
    if mock_cursor.execute.call_count != 3:
        error_msg = f"Expected 3 queries, got {mock_cursor.execute.call_count}"  # pragma: no cover
        raise AssertionError(error_msg)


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
