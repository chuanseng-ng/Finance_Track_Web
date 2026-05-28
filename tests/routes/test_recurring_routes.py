"""This module contains tests for the recurring_routes module."""

import sqlite3
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask

from routes.recurring_routes import recurring_bp


@pytest.fixture
def client():
    """Fixture to create a Flask test client."""
    app = Flask(__name__)
    app.register_blueprint(recurring_bp)
    # pylint: disable=redefined-outer-name
    with app.test_client() as client:
        yield client


@patch("routes.recurring_routes.get_db")
@patch("routes.recurring_routes.setup_stg.convert_to_sgd")
# pylint: disable=redefined-outer-name
def test_add_recurring_success(mock_convert_to_sgd, mock_get_db, client):
    """Test successful addition of a recurring expense."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    mock_convert_to_sgd.return_value = 100.0

    recurring_data = {
        "start_date": "2025-01-01",
        "end_date": "2025-12-31",
        "category": "Subscription",
        "item": "Streaming Service",
        "location": "Online",
        "price": 1200.0,
        "currency": "USD",
    }

    response = client.post("/add_recurring", json=recurring_data)

    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if response.json != {"message": "Recurring expense added successfully"}:
        error_msg = (
            f"Unexpected response message, got {response.json}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    mock_get_db.assert_called_once_with(2025)
    mock_cursor.execute.assert_called_once()
    mock_conn.commit.assert_called_once()
    mock_conn.close.assert_called_once()


@patch("routes.recurring_routes.get_db")
# pylint: disable=redefined-outer-name
def test_add_recurring_error(mock_get_db, client):
    """Test error handling when a database error occurs."""
    mock_get_db.side_effect = sqlite3.DatabaseError("Mocked database error")

    recurring_data = {
        "start_date": "2025-01-01",
        "end_date": "2025-12-31",
        "category": "Subscription",
        "item": "Streaming Service",
        "location": "Online",
        "price": 1200.0,
        "currency": "USD",
    }

    response = client.post("/add_recurring", json=recurring_data)

    if response.status_code != 500:
        error_msg = (
            f"Expected status code 500, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if response.json != {"error": "An internal error has occurred!"}:
        error_msg = f"Expected error message, got {response.json}"  # pragma: no cover
        raise AssertionError(error_msg)
    mock_get_db.assert_called_once()


@patch("routes.recurring_routes.get_db")
@patch("routes.recurring_routes.setup_stg.convert_to_sgd")
# pylint: disable=redefined-outer-name
def test_add_recurring_missing_end_date(mock_convert_to_sgd, mock_get_db, client):
    """Test adding a recurring expense without an end date."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    mock_convert_to_sgd.return_value = 100.0

    recurring_data = {
        "start_date": "2025-01-01",
        "category": "Subscription",
        "item": "Streaming Service",
        "location": "Online",
        "price": 100.0,
        "currency": "USD",
    }

    response = client.post("/add_recurring", json=recurring_data)

    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if response.json != {"message": "Recurring expense added successfully"}:
        error_msg = (
            f"Unexpected response message, got {response.json}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    mock_get_db.assert_called_once_with(2025)
    mock_cursor.execute.assert_called_once()
    mock_conn.commit.assert_called_once()
    mock_conn.close.assert_called_once()


# pylint: disable=redefined-outer-name
def test_add_recurring_missing_fields(client):
    """Test that missing required fields return 400."""
    response = client.post("/add_recurring", json={"start_date": "2025-01-01"})
    assert response.status_code == 400
    assert "Missing fields" in response.json.get("error", "")


# pylint: disable=redefined-outer-name
def test_add_recurring_invalid_currency(client):
    """Test that an unrecognised currency code returns 400."""
    recurring_data = {
        "start_date": "2025-01-01",
        "category": "Subscription",
        "item": "Streaming Service",
        "location": "Online",
        "price": 100.0,
        "currency": "XYZ",
    }
    response = client.post("/add_recurring", json=recurring_data)
    assert response.status_code == 400
    assert "Unsupported currency code" in response.json.get("error", "")


@patch("routes.recurring_routes.get_db")
@patch("routes.recurring_routes.setup_stg.convert_to_sgd", return_value=None)
@patch(
    "routes.recurring_routes.setup_stg.get_api_url",
    return_value="https://test.exchange-api.url/",
)
# pylint: disable=redefined-outer-name
def test_add_recurring_conversion_failure(
    mock_get_api_url, mock_convert, mock_get_db, client
):
    """Test that a failed currency conversion returns 502 without inserting."""
    recurring_data = {
        "start_date": "2025-01-01",
        "category": "Subscription",
        "item": "Streaming Service",
        "location": "Online",
        "price": 100.0,
        "currency": "EUR",
    }
    response = client.post("/add_recurring", json=recurring_data)
    assert response.status_code == 502
    assert "Currency conversion failed" in response.json.get("error", "")
    mock_get_db.assert_not_called()
