"""Integration tests for expense routes against a real SQLite DB."""

import sqlite3

from tests.routes.conftest import seed_expense


def test_add_expense_success(logged_in_client, tmp_db_dir):
    """POST /add_expense inserts a row visible in the DB."""
    resp = seed_expense(logged_in_client)
    assert resp.status_code == 200
    assert resp.json == {"message": "Expense added successfully"}

    with sqlite3.connect(str(tmp_db_dir / "expenses_2025.db")) as conn:
        row = conn.execute(
            "SELECT category, item, price_sgd FROM expenses WHERE date='2025-05-01'"
        ).fetchone()
    # price_sgd is stored as integer cents (10.00 SGD -> 1000).
    assert row == ("Food", "Lunch", 1000)


def test_add_expense_missing_fields(logged_in_client):
    """POST /add_expense without required fields returns 400."""
    resp = logged_in_client.post("/add_expense", json={"date": "2025-05-01"})
    assert resp.status_code == 400
    assert "Missing fields" in resp.json.get("error", "")


def test_add_expense_invalid_currency(logged_in_client):
    """POST /add_expense with unsupported currency returns 400."""
    resp = seed_expense(logged_in_client, currency="XYZ")
    assert resp.status_code == 400
    assert "Unsupported currency code" in resp.json["error"]


def test_add_expense_no_json(logged_in_client):
    """POST /add_expense with no JSON body returns 400."""
    resp = logged_in_client.post("/add_expense", data="not json")
    assert resp.status_code == 400


def test_add_expense_conversion_failure(logged_in_client, monkeypatch):
    """api_url set + convert returns None → 502."""
    monkeypatch.setattr("setup.setup_stg.get_api_url", lambda: "https://test.api/")
    monkeypatch.setattr(
        "routes.expense_routes.setup_stg.convert_to_sgd", lambda u, p, c: None
    )
    resp = seed_expense(logged_in_client, currency="EUR")
    assert resp.status_code == 502
    assert "Currency conversion failed" in resp.json["error"]


def test_edit_expense_success(logged_in_client, tmp_db_dir):
    """POST /expense/<id>/edit updates the field in the DB."""
    seed_expense(logged_in_client)
    with sqlite3.connect(str(tmp_db_dir / "expenses_2025.db")) as conn:
        row = conn.execute("SELECT id FROM expenses WHERE date='2025-05-01'").fetchone()
    expense_id = row[0]

    resp = logged_in_client.post(
        f"/expense/{expense_id}/edit",
        json={"column": "item", "value": "Dinner", "year": 2025},
    )
    assert resp.status_code == 200
    assert resp.json == {"success": True}

    with sqlite3.connect(str(tmp_db_dir / "expenses_2025.db")) as conn:
        updated = conn.execute(
            "SELECT item FROM expenses WHERE id=?", (expense_id,)
        ).fetchone()
    assert updated[0] == "Dinner"


def test_edit_expense_invalid_column(logged_in_client):
    """POST /expense/<id>/edit with non-whitelisted column returns 400."""
    resp = logged_in_client.post(
        "/expense/1/edit",
        json={"column": "DROP TABLE", "value": "x", "year": 2025},
    )
    assert resp.status_code == 400
    assert "Invalid column" in resp.json["error"]


def test_edit_expense_missing_year(logged_in_client):
    """POST /expense/<id>/edit without year returns 400."""
    resp = logged_in_client.post(
        "/expense/1/edit", json={"column": "item", "value": "x"}
    )
    assert resp.status_code == 400
    assert "Missing year" in resp.json["error"]


def test_edit_expense_not_found(logged_in_client):
    """POST /expense/<id>/edit for a non-existent row returns 404."""
    resp = logged_in_client.post(
        "/expense/99999/edit",
        json={"column": "item", "value": "x", "year": 2025},
    )
    assert resp.status_code == 404


def test_delete_expense_success(logged_in_client, tmp_db_dir):
    """POST /expense/<id>/delete removes the row from the DB."""
    seed_expense(logged_in_client)
    with sqlite3.connect(str(tmp_db_dir / "expenses_2025.db")) as conn:
        row = conn.execute("SELECT id FROM expenses WHERE date='2025-05-01'").fetchone()
    expense_id = row[0]

    resp = logged_in_client.post(f"/expense/{expense_id}/delete", json={"year": 2025})
    assert resp.status_code == 200
    assert resp.json == {"success": True}

    with sqlite3.connect(str(tmp_db_dir / "expenses_2025.db")) as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM expenses WHERE id=?", (expense_id,)
        ).fetchone()[0]
    assert count == 0


def test_delete_expense_not_found(logged_in_client):
    """POST /expense/<id>/delete for non-existent row returns 404."""
    resp = logged_in_client.post("/expense/99999/delete", json={"year": 2025})
    assert resp.status_code == 404


def test_delete_expense_missing_year(logged_in_client):
    """POST /expense/<id>/delete without year returns 400."""
    resp = logged_in_client.post("/expense/1/delete", json={})
    assert resp.status_code == 400
    assert "Missing year" in resp.json["error"]


def test_delete_expense_no_json(logged_in_client):
    """POST /expense/<id>/delete with no JSON body returns 400."""
    resp = logged_in_client.post("/expense/1/delete", data="not json")
    assert resp.status_code == 400
