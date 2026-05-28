"""This module contains tests for the plot_routes module."""

import sqlite3
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask
from flask_wtf import CSRFProtect

from routes.plot_routes import plot_bp


# pylint: disable=redefined-outer-name
@pytest.fixture
def client():
    """Fixture to create a Flask test client."""
    app = Flask(__name__, template_folder="../../src/templates")
    app.secret_key = "test_secret_key"
    app.config["WTF_CSRF_ENABLED"] = False
    CSRFProtect(app)
    app.register_blueprint(plot_bp)

    def _stub():
        return "stub"  # pragma: no cover

    for ep in (
        "index.index",
        "index.expenses_list",
        "budget.budgets_list",
        "admin.login",
    ):
        app.add_url_rule(f"/_stub/{ep}", endpoint=ep, view_func=_stub)

    with app.test_client() as client:
        yield client


@patch("routes.plot_routes.get_db")
@patch("routes.plot_routes.go.Figure")
# pylint: disable=redefined-outer-name
def test_plot_expenditure_success(mock_figure, mock_get_db, client):
    """Test the plot_expenditure route with Plotly."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    mock_cursor.fetchall.side_effect = [
        [("01", 100.0), ("02", 200.0)],
        [("01", 300.0), ("02", 400.0)],
    ]

    mock_fig_instance = MagicMock()
    mock_figure.return_value = mock_fig_instance
    mock_fig_instance.to_html.side_effect = [
        "<div>Mock Monthly Plot</div>",
        "<div>Mock Yearly Plot</div>",
    ]

    response = client.get("/plot_expenditure")

    print(response.data)
    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if b"<div>Mock Monthly Plot</div>" not in response.data:
        error_msg = "Monthly plot HTML not found in response data"  # pragma: no cover
        raise AssertionError(error_msg)
    if b"<div>Mock Yearly Plot</div>" not in response.data:
        error_msg = "Yearly plot HTML not found in response data"  # pragma: no cover
        raise AssertionError(error_msg)
    mock_get_db.assert_called_once()
    if mock_cursor.execute.call_count != 2:
        error_msg = (  # pragma: no cover
            f"Expected 2 queries, got {mock_cursor.execute.call_count}"
        )
        raise AssertionError(error_msg)
    mock_figure.assert_called()
    if mock_fig_instance.add_trace.call_count != 2:
        error_msg = (  # pragma: no cover
            f"Expected 2 traces, got {mock_fig_instance.add_trace.call_count}"
        )
        raise AssertionError(error_msg)
    if mock_fig_instance.update_layout.call_count != 2:
        n = mock_fig_instance.update_layout.call_count  # pragma: no cover
        error_msg = f"Expected 2 layout updates, got {n}"  # pragma: no cover
        raise AssertionError(error_msg)
    if mock_fig_instance.to_html.call_count != 2:
        error_msg = (  # pragma: no cover
            f"Expected 2 HTML generations, got {mock_fig_instance.to_html.call_count}"
        )
        raise AssertionError(error_msg)


@patch("routes.plot_routes.get_multi_year_db")
@patch("routes.plot_routes.go.Figure")
def test_plot_custom_expenditure_success(mock_figure, mock_get_multi_year_db, client):
    """Test the plot_custom_expenditure route with Plotly."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    mock_cursor.fetchall.return_value = [
        ("2023-11-01", 150.0),
        ("2023-11-02", 250.0),
    ]
    mock_ctx = MagicMock()
    mock_ctx.__enter__ = MagicMock(return_value=(mock_conn, {2023: "main"}))
    mock_ctx.__exit__ = MagicMock(return_value=False)
    mock_get_multi_year_db.return_value = mock_ctx

    mock_fig_instance = MagicMock()
    mock_figure.return_value = mock_fig_instance
    mock_fig_instance.to_html.return_value = "<div>Mock Custom Plot</div>"

    response = client.get(
        "/plot_custom_expenditure?start_date=2023-11-01&end_date=2023-11-02"
    )

    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if b"<div>Mock Custom Plot</div>" not in response.data:
        error_msg = "Custom plot HTML not found in response data"  # pragma: no cover
        raise AssertionError(error_msg)
    mock_get_multi_year_db.assert_called_once()
    mock_cursor.execute.assert_called_once()
    mock_figure.assert_called()
    mock_fig_instance.add_trace.assert_called()
    mock_fig_instance.update_layout.assert_called()
    mock_fig_instance.to_html.assert_called_once()


@patch("routes.plot_routes.get_db")
# pylint: disable=redefined-outer-name
def test_plot_expenditure_error(mock_get_db, client):
    """Test error handling for the /plot_expenditure route."""
    mock_get_db.side_effect = sqlite3.DatabaseError("Mocked database error")

    response = client.get("/plot_expenditure")

    if response.status_code != 500:
        error_msg = (
            f"Expected status code 500, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if response.json != {"error": "An internal error has occurred!"}:
        error_msg = f"Expected error message, got {response.json}"  # pragma: no cover
        raise AssertionError(error_msg)
    mock_get_db.assert_called_once()


@patch("routes.plot_routes.get_db")
# pylint: disable=redefined-outer-name
def test_plot_custom_expenditure_missing_params(mock_get_db, client):
    """Test error handling for missing query parameters in /plot_custom_expenditure."""
    response = client.get("/plot_custom_expenditure")

    if response.status_code != 400:
        error_msg = (
            f"Expected status code 400, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if response.json != {"error": "Start date and end date are required"}:
        error_msg = f"Expected error message, got {response.json}"  # pragma: no cover
        raise AssertionError(error_msg)
    mock_get_db.assert_not_called()


@patch("routes.plot_routes.get_multi_year_db")
# pylint: disable=redefined-outer-name
def test_plot_custom_expenditure_error(mock_get_multi_year_db, client):
    """Test error handling for the /plot_custom_expenditure route."""
    mock_get_multi_year_db.side_effect = sqlite3.DatabaseError("Mocked database error")

    response = client.get(
        "/plot_custom_expenditure?start_date=2025-03-01&end_date=2025-03-02"
    )

    if response.status_code != 500:
        error_msg = (
            f"Expected status code 500, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if response.json != {"error": "An internal error has occurred!"}:
        error_msg = f"Expected error message, got {response.json}"  # pragma: no cover
        raise AssertionError(error_msg)
    mock_get_multi_year_db.assert_called_once()


# --- plot_category_breakdown tests ---


@patch("routes.plot_routes.get_db")
@patch("routes.plot_routes.go.Figure")
# pylint: disable=redefined-outer-name
def test_plot_category_breakdown_with_data(mock_figure, mock_get_db, client):
    """Category breakdown renders chart when data exists."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchall.return_value = [("Food", 120.0), ("Transport", 50.0)]
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    mock_fig = MagicMock()
    mock_figure.return_value = mock_fig
    mock_fig.to_html.return_value = "<div>Category Chart</div>"

    response = client.get("/plot_category_breakdown?year=2025&month=05")
    assert response.status_code == 200
    assert b"Category Chart" in response.data


@patch("routes.plot_routes.get_db")
@patch("routes.plot_routes.go.Figure")
# pylint: disable=redefined-outer-name
def test_plot_category_breakdown_empty(mock_figure, mock_get_db, client):
    """Category breakdown renders with no-data chart when table is empty."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchall.return_value = []
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    mock_fig = MagicMock()
    mock_figure.return_value = mock_fig
    mock_fig.to_html.return_value = "<div>No Data</div>"

    response = client.get("/plot_category_breakdown")
    assert response.status_code == 200
    assert b"No Data" in response.data
