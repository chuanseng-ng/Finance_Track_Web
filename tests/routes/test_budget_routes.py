"""Integration tests for budget routes against a real SQLite DB."""

import sqlite3
from contextlib import closing

from tests.routes.conftest import seed_budget


def test_budgets_list_empty(logged_in_client):
    """GET /budgets with no data renders the empty-state message."""
    response = logged_in_client.get("/budgets?year=2025")
    assert response.status_code == 200
    assert b"No budgets set for 2025 yet" in response.data


def test_budgets_list_with_data(logged_in_client, tmp_db_dir):
    """GET /budgets after seeding renders the budget entries."""
    seed_budget(logged_in_client, category="Food", monthly_amount=500.0, year=2025)
    seed_budget(logged_in_client, category="Transport", monthly_amount=200.0, year=2025)

    response = logged_in_client.get("/budgets?year=2025")
    assert response.status_code == 200
    assert b"Food" in response.data
    assert b"Transport" in response.data


def test_upsert_budget_create(logged_in_client, tmp_db_dir):
    """POST /budgets inserts a new budget row in the DB."""
    resp = seed_budget(
        logged_in_client, category="Food", monthly_amount=500.0, year=2025
    )
    assert resp.status_code == 200
    assert resp.json == {"success": True}

    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        row = conn.execute(
            "SELECT category, monthly_amount FROM budgets WHERE category='Food'"
        ).fetchone()
    # monthly_amount is stored as integer cents (500.00 -> 50000).
    assert row == ("Food", 50000)


def test_upsert_budget_overwrite(logged_in_client, tmp_db_dir):
    """POST /budgets with existing category updates the amount (upsert)."""
    seed_budget(logged_in_client, category="Food", monthly_amount=300.0, year=2025)
    resp = seed_budget(
        logged_in_client, category="Food", monthly_amount=600.0, year=2025
    )
    assert resp.status_code == 200
    assert resp.json == {"success": True}

    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        row = conn.execute(
            "SELECT monthly_amount FROM budgets WHERE category='Food'"
        ).fetchone()
    assert row[0] == 60000


def test_upsert_budget_missing_fields(logged_in_client):
    """POST /budgets without required fields returns 400."""
    response = logged_in_client.post("/budgets", json={"category": "Food"})
    assert response.status_code == 400
    assert "Missing required fields" in response.json.get("error", "")


def test_upsert_budget_no_body(logged_in_client):
    """POST /budgets without JSON body returns 400."""
    response = logged_in_client.post("/budgets", data="not json")
    assert response.status_code == 400


def test_delete_budget_success(logged_in_client, tmp_db_dir):
    """POST /budgets/<id>/delete soft-deletes the budget row."""
    seed_budget(logged_in_client, category="Food", monthly_amount=500.0, year=2025)
    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        row = conn.execute("SELECT id FROM budgets WHERE category='Food'").fetchone()
    budget_id = row[0]

    resp = logged_in_client.post(f"/budgets/{budget_id}/delete", json={"year": 2025})
    assert resp.status_code == 200
    assert resp.json == {
        "success": True,
        "id": budget_id,
        "type": "budget",
        "restore_url": f"/budgets/{budget_id}/restore",
    }

    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM budgets WHERE id=? AND deleted_at IS NULL",
            (budget_id,),
        ).fetchone()[0]
    assert count == 0


def test_delete_budget_not_found(logged_in_client):
    """POST /budgets/<id>/delete for non-existent budget returns 404."""
    response = logged_in_client.post("/budgets/99999/delete", json={"year": 2025})
    assert response.status_code == 404


def test_delete_budget_missing_year(logged_in_client):
    """POST /budgets/<id>/delete without year returns 400."""
    response = logged_in_client.post("/budgets/1/delete", json={})
    assert response.status_code == 400
    assert "Missing year" in response.json.get("error", "")
