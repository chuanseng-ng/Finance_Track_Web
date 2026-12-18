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
    "repository.system.get_db",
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


def test_healthz_refused_migration_returns_503(client, tmp_db_dir, caplog):
    """A refused cents migration on the current year's file fails /healthz."""
    from contextlib import closing
    from datetime import date

    from setup.setup_db import _create_schema, reset_init_cache

    path = tmp_db_dir / f"expenses_{date.today().year}.db"
    for leftover in tmp_db_dir.glob(f"{path.name}*"):
        leftover.unlink()
    reset_init_cache()
    with closing(sqlite3.connect(str(path))) as conn:
        _create_schema(conn)
        conn.execute("INSERT INTO budgets (category, monthly_amount) VALUES ('a', 'x')")
        conn.commit()
    with caplog.at_level(logging.ERROR, logger="routes.health_routes"):
        response = client.get("/healthz")
    assert response.status_code == 503
    assert "refusing cents migration" in caplog.text
    assert "budgets" in caplog.text
