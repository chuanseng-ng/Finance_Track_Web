"""This module contains tests for the expense_routes module."""

from unittest.mock import MagicMock, patch

import pytest
from flask import Flask

from routes.expense_routes import expense_bp


@pytest.fixture
def client():
    """Fixture to create a Flask test client."""
    app = Flask(__name__)
    app.register_blueprint(expense_bp)
    # pylint: disable=redefined-outer-name
    with app.test_client() as client:
        yield client


@patch("routes.expense_routes.get_db")
@patch("routes.expense_routes.setup_stg.convert_to_sgd")
# pylint: disable=redefined-outer-name
def test_add_expense_success(mock_convert_to_sgd, mock_get_db, client):
    """Test successful addition of an expense."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    mock_convert_to_sgd.return_value = 75.0

    expense_data = {
        "date": "2025-03-26",
        "category": "Food",
        "item": "Lunch",
        "location": "Restaurant",
        "price": 50.0,
        "currency": "USD",
    }

    response = client.post("/add_expense", json=expense_data)

    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if response.json != {"message": "Expense added successfully"}:
        error_msg = (
            f"Unexpected response message, got {response.json}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    mock_get_db.assert_called_once_with(2025)
    mock_cursor.execute.assert_called_once()


@patch("routes.expense_routes.get_db")
# pylint: disable=redefined-outer-name
def test_add_expense_error(mock_get_db, client):
    """Test error handling when a KeyError occurs."""
    mock_get_db.side_effect = KeyError("Mocked KeyError")

    expense_data = {
        "date": "2025-03-26",
        "category": "Food",
        "item": "Lunch",
        "location": "Restaurant",
        "price": 50.0,
        "currency": "USD",
    }

    response = client.post("/add_expense", json=expense_data)

    if response.status_code != 500:
        error_msg = (
            f"Expected status code 500, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if response.json != {"error": "An internal error has occurred!"}:
        error_msg = f"Expected error message, got {response.json}"  # pragma: no cover
        raise AssertionError(error_msg)


# pylint: disable=redefined-outer-name
def test_add_expense_missing_fields(client):
    """Test that missing required fields return 400."""
    response = client.post("/add_expense", json={"date": "2025-01-01"})
    assert response.status_code == 400
    assert "Missing fields" in response.json.get("error", "")


# pylint: disable=redefined-outer-name
def test_add_expense_no_body(client):
    """Test that a non-JSON request returns 400."""
    response = client.post("/add_expense", data="not json")
    assert response.status_code == 400


# pylint: disable=redefined-outer-name
def test_add_expense_invalid_currency(client):
    """Test that an unrecognised currency code returns 400."""
    expense_data = {
        "date": "2025-03-26",
        "category": "Food",
        "item": "Lunch",
        "location": "Restaurant",
        "price": 50.0,
        "currency": "XYZ",
    }
    response = client.post("/add_expense", json=expense_data)
    assert response.status_code == 400
    assert "Unsupported currency code" in response.json.get("error", "")


@patch("routes.expense_routes.get_db")
@patch("routes.expense_routes.setup_stg.convert_to_sgd", return_value=None)
@patch(
    "routes.expense_routes.setup_stg.get_api_url",
    return_value="https://test.exchange-api.url/",
)
# pylint: disable=redefined-outer-name
def test_add_expense_conversion_failure(
    mock_get_api_url, mock_convert, mock_get_db, client
):
    """Test that a failed currency conversion returns 502 without inserting."""
    expense_data = {
        "date": "2025-03-26",
        "category": "Food",
        "item": "Lunch",
        "location": "Restaurant",
        "price": 50.0,
        "currency": "EUR",
    }
    response = client.post("/add_expense", json=expense_data)
    assert response.status_code == 502
    assert "Currency conversion failed" in response.json.get("error", "")
    mock_get_db.assert_not_called()


# --- edit_expense tests ---


@patch("routes.expense_routes.get_db")
# pylint: disable=redefined-outer-name
def test_edit_expense_success(mock_get_db, client):
    """Edit a valid column on an existing expense row."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.rowcount = 1
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    response = client.post(
        "/expense/1/edit",
        json={"column": "category", "value": "Transport", "year": 2025},
    )
    assert response.status_code == 200
    assert response.json == {"success": True}


# pylint: disable=redefined-outer-name
def test_edit_expense_invalid_column(client):
    """Edit with a disallowed column returns 400."""
    response = client.post(
        "/expense/1/edit",
        json={"column": "id", "value": "99", "year": 2025},
    )
    assert response.status_code == 400
    assert "Invalid column" in response.json.get("error", "")


# pylint: disable=redefined-outer-name
def test_edit_expense_missing_year(client):
    """Edit without year returns 400."""
    response = client.post(
        "/expense/1/edit",
        json={"column": "category", "value": "Food"},
    )
    assert response.status_code == 400
    assert "Missing year" in response.json.get("error", "")


@patch("routes.expense_routes.get_db")
# pylint: disable=redefined-outer-name
def test_edit_expense_not_found(mock_get_db, client):
    """Edit on a non-existent row returns 404."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.rowcount = 0
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    response = client.post(
        "/expense/999/edit",
        json={"column": "category", "value": "Food", "year": 2025},
    )
    assert response.status_code == 404


# pylint: disable=redefined-outer-name
def test_edit_expense_no_body(client):
    """Edit with no JSON body returns 400."""
    response = client.post("/expense/1/edit", data="not json")
    assert response.status_code == 400


# --- delete_expense tests ---


@patch("routes.expense_routes.get_db")
# pylint: disable=redefined-outer-name
def test_delete_expense_success(mock_get_db, client):
    """Delete an existing expense row."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.rowcount = 1
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    response = client.post("/expense/1/delete", json={"year": 2025})
    assert response.status_code == 200
    assert response.json == {"success": True}


@patch("routes.expense_routes.get_db")
# pylint: disable=redefined-outer-name
def test_delete_expense_not_found(mock_get_db, client):
    """Delete on a non-existent row returns 404."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.rowcount = 0
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    response = client.post("/expense/999/delete", json={"year": 2025})
    assert response.status_code == 404


# pylint: disable=redefined-outer-name
def test_delete_expense_missing_year(client):
    """Delete without year returns 400."""
    response = client.post("/expense/1/delete", json={})
    assert response.status_code == 400
    assert "Missing year" in response.json.get("error", "")
