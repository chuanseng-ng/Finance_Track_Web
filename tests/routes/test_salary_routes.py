"""Integration tests for salary routes against a real SQLite DB."""

import sqlite3
from contextlib import closing

from tests.routes.conftest import seed_salary


def test_add_salary_success(logged_in_client, tmp_db_dir):
    """POST /add_salary inserts a salary row visible in the DB."""
    resp = seed_salary(logged_in_client)
    assert resp.status_code == 200
    assert resp.json == {"message": "Salary added successfully"}

    with closing(sqlite3.connect(str(tmp_db_dir / "expenses_2025.db"))) as conn:
        row = conn.execute(
            "SELECT amount, ori_amount, currency FROM salary "
            "WHERE start_date='2025-01-01'"
        ).fetchone()
    # amount + ori_amount are stored as integer cents (5000.00 -> 500000).
    assert row == (500000, 500000, "SGD")


def test_add_salary_persists_original_currency(logged_in_client, tmp_db_dir):
    """Non-SGD salary stores both ori_amount and currency alongside amount.

    With no api_url configured (autouse fixture) the SGD amount falls back to
    the raw amount, but ori_amount + currency still reflect the user's input.
    """
    resp = seed_salary(
        logged_in_client, start_date="2025-02-01", amount=4000.0, currency="USD"
    )
    assert resp.status_code == 200

    with closing(sqlite3.connect(str(tmp_db_dir / "expenses_2025.db"))) as conn:
        row = conn.execute(
            "SELECT ori_amount, currency FROM salary WHERE start_date='2025-02-01'"
        ).fetchone()
    assert row == (400000, "USD")


def test_add_salary_closes_previous_open_ended(logged_in_client, tmp_db_dir):
    """Adding a second salary closes the open-ended end_date of the first."""
    seed_salary(logged_in_client, start_date="2025-01-01", amount=4000.0)
    seed_salary(logged_in_client, start_date="2025-06-01", amount=5000.0)

    with closing(sqlite3.connect(str(tmp_db_dir / "expenses_2025.db"))) as conn:
        first = conn.execute(
            "SELECT end_date FROM salary WHERE start_date='2025-01-01'"
        ).fetchone()
    assert first[0] != ""


def test_add_salary_missing_fields(logged_in_client):
    """POST /add_salary without required fields returns 400."""
    response = logged_in_client.post("/add_salary", json={"start_date": "2025-01-01"})
    assert response.status_code == 400
    assert "Missing fields" in response.json.get("error", "")


def test_add_salary_invalid_currency(logged_in_client):
    """POST /add_salary with unsupported currency returns 400."""
    resp = seed_salary(logged_in_client, currency="XYZ")
    assert resp.status_code == 400
    assert "Unsupported currency code" in resp.json["error"]


def test_add_salary_no_json(logged_in_client):
    """POST /add_salary with no JSON body returns 400."""
    resp = logged_in_client.post("/add_salary", data="not json")
    assert resp.status_code == 400


def test_add_salary_conversion_failure(logged_in_client, monkeypatch):
    """api_url set + convert returns None → 502."""
    monkeypatch.setattr("setup.setup_stg.get_api_url", lambda: "https://test.api/")
    monkeypatch.setattr(
        "routes.salary_routes.setup_stg.convert_to_sgd", lambda u, p, c: None
    )
    resp = seed_salary(logged_in_client, currency="EUR")
    assert resp.status_code == 502
    assert "Currency conversion failed" in resp.json["error"]


def test_add_salary_error(logged_in_client, monkeypatch):
    """DB error during insert returns 500."""
    import sqlite3 as _sqlite3
    from unittest.mock import patch

    with patch(
        "routes.salary_routes.get_db",
        side_effect=_sqlite3.DatabaseError("Mocked DB error"),
    ):
        resp = seed_salary(logged_in_client)
    assert resp.status_code == 500
    assert "An internal error has occurred!" in resp.json["error"]
