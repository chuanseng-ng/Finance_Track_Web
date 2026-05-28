"""Tests for the /healthz liveness endpoint."""

import sqlite3
from unittest.mock import patch, MagicMock

import pytest
from flask import Flask

from routes.health_routes import health_bp


@pytest.fixture
def client():
    """Minimal app with only the health blueprint registered."""
    app = Flask(__name__)
    app.register_blueprint(health_bp)
    with app.test_client() as c:
        yield c


@patch("routes.health_routes.get_db")
def test_healthz_ok(mock_get_db, client):
    """GET /healthz returns 200 {"status": "ok"} when the DB is reachable."""
    mock_conn = MagicMock()
    mock_get_db.return_value = mock_conn

    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json == {"status": "ok"}
    mock_get_db.assert_called_once()


@patch("routes.health_routes.get_db")
def test_healthz_error(mock_get_db, client):
    """GET /healthz returns 503 {"status": "error"} when the DB is unreachable."""
    mock_get_db.side_effect = sqlite3.DatabaseError("Mocked DB failure")

    response = client.get("/healthz")

    assert response.status_code == 503
    assert response.json == {"status": "error"}
