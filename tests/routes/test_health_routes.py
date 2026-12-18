"""Tests for the /healthz liveness endpoint."""

import logging
import sqlite3
from unittest.mock import patch


def test_healthz_ok(client):
    """GET /healthz returns 200 {"status": "ok"} with a real DB."""
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json == {"status": "ok"}


@patch(
    "routes.health_routes.get_db",
    side_effect=sqlite3.DatabaseError("Mocked DB failure"),
)
def test_healthz_error(mock_get_db, client, caplog):
    """GET /healthz returns 503 and logs the cause when the DB probe raises."""
    with caplog.at_level(logging.ERROR, logger="routes.health_routes"):
        response = client.get("/healthz")
    assert response.status_code == 503
    assert response.json == {"status": "error"}
    assert "Health check failed" in caplog.text
    assert "Mocked DB failure" in caplog.text
