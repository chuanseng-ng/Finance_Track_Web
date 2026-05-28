"""This module contains tests for the salary_routes module."""

import sqlite3
from unittest.mock import patch, MagicMock
import pytest
from flask import Flask
from routes.salary_routes import salary_bp


@pytest.fixture
def client():
    """Fixture to create a Flask test client."""
    app = Flask(__name__)
    app.register_blueprint(salary_bp)
    # pylint: disable=redefined-outer-name
    with app.test_client() as client:
        yield client


@patch("routes.salary_routes.get_db")
@patch("routes.salary_routes.setup_stg.convert_to_sgd")
# pylint: disable=redefined-outer-name
def test_add_salary_success(mock_convert_to_sgd, mock_get_db, client):
    """Test successful addition of a salary."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    mock_convert_to_sgd.return_value = 5000.0

    mock_cursor.fetchone.side_effect = [
        (0,),
    ]

    salary_data = {
        "start_date": "2025-01-01",
        "amount": 5000.0,
        "currency": "USD",
    }

    response = client.post("/add_salary", json=salary_data)

    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if response.json != {"message": "Salary added successfully"}:
        error_msg = (
            f"Unexpected response message, got {response.json}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    mock_get_db.assert_called_once_with(2025)
    mock_cursor.execute.assert_called()
    mock_conn.commit.assert_called_once()
    mock_conn.close.assert_called_once()


@patch("routes.salary_routes.get_db")
@patch("routes.salary_routes.setup_stg.convert_to_sgd")
# pylint: disable=redefined-outer-name
def test_add_salary_with_previous_entry(mock_convert_to_sgd, mock_get_db, client):
    """Test adding a salary when a previous entry exists."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    mock_convert_to_sgd.return_value = 5000.0

    mock_cursor.fetchone.side_effect = [
        (1,),
    ]

    salary_data = {
        "start_date": "2025-01-01",
        "amount": 5000.0,
        "currency": "USD",
    }

    response = client.post("/add_salary", json=salary_data)

    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if response.json != {"message": "Salary added successfully"}:
        error_msg = (
            f"Unexpected response message, got {response.json}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    mock_get_db.assert_called_once_with(2025)
    if mock_cursor.execute.call_count != 3:
        error_msg = f"Expected 3 calls to execute, got {mock_cursor.execute.call_count}"  # pragma: no cover
        raise AssertionError(error_msg)
    mock_conn.commit.assert_called_once()
    mock_conn.close.assert_called_once()


@patch("routes.salary_routes.get_db")
# pylint: disable=redefined-outer-name
def test_add_salary_error(mock_get_db, client):
    """Test error handling when a database error occurs."""
    mock_get_db.side_effect = sqlite3.DatabaseError("Mocked database error")

    salary_data = {
        "start_date": "2025-01-01",
        "amount": 5000.0,
        "currency": "USD",
    }

    response = client.post("/add_salary", json=salary_data)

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
def test_add_salary_missing_fields(client):
    """Test that missing required fields return 400."""
    response = client.post("/add_salary", json={"start_date": "2025-01-01"})
    assert response.status_code == 400
    assert "Missing fields" in response.json.get("error", "")


# pylint: disable=redefined-outer-name
def test_add_salary_invalid_currency(client):
    """Test that an unrecognised currency code returns 400."""
    salary_data = {
        "start_date": "2025-01-01",
        "amount": 5000.0,
        "currency": "XYZ",
    }
    response = client.post("/add_salary", json=salary_data)
    assert response.status_code == 400
    assert "Unsupported currency code" in response.json.get("error", "")


@patch("routes.salary_routes.get_db")
@patch("routes.salary_routes.setup_stg.convert_to_sgd", return_value=None)
@patch("routes.salary_routes.API_URL", "https://test.exchange-api.url/")
# pylint: disable=redefined-outer-name
def test_add_salary_conversion_failure(mock_convert, mock_get_db, client):
    """Test that a failed currency conversion returns 502 without inserting."""
    salary_data = {
        "start_date": "2025-01-01",
        "amount": 5000.0,
        "currency": "EUR",
    }
    response = client.post("/add_salary", json=salary_data)
    assert response.status_code == 502
    assert "Currency conversion failed" in response.json.get("error", "")
    mock_get_db.assert_not_called()
