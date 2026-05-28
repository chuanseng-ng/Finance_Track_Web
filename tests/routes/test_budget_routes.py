"""Tests for budget_routes."""

from unittest.mock import MagicMock, patch

import pytest
from flask import Flask
from flask_wtf import CSRFProtect

from routes.admin_routes import admin_bp
from routes.budget_routes import budget_bp


@pytest.fixture
def client():
    """Fixture to create a Flask test client."""
    app = Flask(__name__, template_folder="../../src/templates")
    app.secret_key = "test_secret_key"
    app.config["WTF_CSRF_ENABLED"] = False
    CSRFProtect(app)
    app.register_blueprint(budget_bp)
    app.register_blueprint(admin_bp, url_prefix="/admin")

    def _stub():
        return "stub"  # pragma: no cover

    for ep in ("index.index", "index.expenses_list"):
        app.add_url_rule(f"/_stub/{ep}", endpoint=ep, view_func=_stub)

    with app.test_client() as client:  # pylint: disable=redefined-outer-name
        yield client


@patch("routes.budget_routes.get_db")
# pylint: disable=redefined-outer-name
def test_budgets_list_empty(mock_get_db, client):
    """GET /budgets renders page with no budgets."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchall.return_value = []
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    response = client.get("/budgets?year=2025")
    assert response.status_code == 200
    assert b"No budgets set yet" in response.data


@patch("routes.budget_routes.get_db")
# pylint: disable=redefined-outer-name
def test_budgets_list_with_data(mock_get_db, client):
    """GET /budgets renders existing budgets."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchall.return_value = [(1, "Food", 500.0), (2, "Transport", 200.0)]
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    response = client.get("/budgets?year=2025")
    assert response.status_code == 200
    assert b"Food" in response.data
    assert b"Transport" in response.data


@patch("routes.budget_routes.get_db")
# pylint: disable=redefined-outer-name
def test_upsert_budget_create(mock_get_db, client):
    """POST /budgets creates a new budget entry."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    response = client.post(
        "/budgets",
        json={"category": "Food", "monthly_amount": 500.0, "year": 2025},
    )
    assert response.status_code == 200
    assert response.json == {"success": True}
    mock_cursor.execute.assert_called_once()


@patch("routes.budget_routes.get_db")
# pylint: disable=redefined-outer-name
def test_upsert_budget_overwrite(mock_get_db, client):
    """POST /budgets with existing category updates the amount (upsert)."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    client.post(
        "/budgets", json={"category": "Food", "monthly_amount": 300.0, "year": 2025}
    )
    response = client.post(
        "/budgets",
        json={"category": "Food", "monthly_amount": 600.0, "year": 2025},
    )
    assert response.status_code == 200
    assert response.json == {"success": True}


# pylint: disable=redefined-outer-name
def test_upsert_budget_missing_fields(client):
    """POST /budgets without required fields returns 400."""
    response = client.post("/budgets", json={"category": "Food"})
    assert response.status_code == 400
    assert "Missing required fields" in response.json.get("error", "")


# pylint: disable=redefined-outer-name
def test_upsert_budget_no_body(client):
    """POST /budgets without JSON body returns 400."""
    response = client.post("/budgets", data="not json")
    assert response.status_code == 400


@patch("routes.budget_routes.get_db")
# pylint: disable=redefined-outer-name
def test_delete_budget_success(mock_get_db, client):
    """DELETE budget entry returns success."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.rowcount = 1
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    response = client.post("/budgets/1/delete", json={"year": 2025})
    assert response.status_code == 200
    assert response.json == {"success": True}


@patch("routes.budget_routes.get_db")
# pylint: disable=redefined-outer-name
def test_delete_budget_not_found(mock_get_db, client):
    """Deleting non-existent budget returns 404."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.rowcount = 0
    mock_conn.cursor.return_value = mock_cursor
    mock_get_db.return_value = mock_conn

    response = client.post("/budgets/999/delete", json={"year": 2025})
    assert response.status_code == 404


# pylint: disable=redefined-outer-name
def test_delete_budget_missing_year(client):
    """Delete without year returns 400."""
    response = client.post("/budgets/1/delete", json={})
    assert response.status_code == 400
    assert "Missing year" in response.json.get("error", "")
