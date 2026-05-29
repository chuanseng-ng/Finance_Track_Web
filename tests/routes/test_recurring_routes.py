"""Integration tests for recurring expense routes against a real SQLite DB."""

import sqlite3

from tests.routes.conftest import seed_recurring


def test_add_recurring_success(logged_in_client, tmp_db_dir):
    """POST /add_recurring inserts a row visible in the DB."""
    resp = seed_recurring(logged_in_client)
    assert resp.status_code == 200
    assert resp.json == {"message": "Recurring expense added successfully"}

    with sqlite3.connect(str(tmp_db_dir / "expenses_2025.db")) as conn:
        row = conn.execute(
            "SELECT category, item FROM recurring_expenses"
            " WHERE start_date='2025-01-01'"
        ).fetchone()
    assert row == ("Subscription", "Service")


def test_add_recurring_missing_end_date(logged_in_client, tmp_db_dir):
    """POST /add_recurring without end_date stores open-ended recurring expense."""
    resp = seed_recurring(logged_in_client, end_date=None)
    assert resp.status_code == 200

    with sqlite3.connect(str(tmp_db_dir / "expenses_2025.db")) as conn:
        row = conn.execute(
            "SELECT end_date FROM recurring_expenses WHERE start_date='2025-01-01'"
        ).fetchone()
    assert row is not None


def test_add_recurring_missing_fields(logged_in_client):
    """POST /add_recurring without required fields returns 400."""
    response = logged_in_client.post(
        "/add_recurring", json={"start_date": "2025-01-01"}
    )
    assert response.status_code == 400
    assert "Missing fields" in response.json.get("error", "")


def test_add_recurring_invalid_currency(logged_in_client):
    """POST /add_recurring with unsupported currency returns 400."""
    resp = seed_recurring(logged_in_client, currency="XYZ")
    assert resp.status_code == 400
    assert "Unsupported currency code" in resp.json["error"]


def test_add_recurring_no_json(logged_in_client):
    """POST /add_recurring with no JSON body returns 400."""
    resp = logged_in_client.post("/add_recurring", data="not json")
    assert resp.status_code == 400


def test_add_recurring_conversion_failure(logged_in_client, monkeypatch):
    """api_url set + convert returns None → 502."""
    monkeypatch.setattr("setup.setup_stg.get_api_url", lambda: "https://test.api/")
    monkeypatch.setattr(
        "routes.recurring_routes.setup_stg.convert_to_sgd", lambda u, p, c: None
    )
    resp = seed_recurring(logged_in_client, currency="EUR")
    assert resp.status_code == 502
    assert "Currency conversion failed" in resp.json["error"]


def test_add_recurring_error(logged_in_client, monkeypatch):
    """DB error during insert returns 500."""
    import sqlite3 as _sqlite3
    from unittest.mock import patch

    with patch(
        "routes.recurring_routes.get_db",
        side_effect=_sqlite3.DatabaseError("Mocked DB error"),
    ):
        resp = seed_recurring(logged_in_client)
    assert resp.status_code == 500
    assert "An internal error has occurred!" in resp.json["error"]
