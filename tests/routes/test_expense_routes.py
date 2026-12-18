"""Integration tests for expense routes against a real SQLite DB."""

import sqlite3
from contextlib import closing

import pytest

from tests.routes.conftest import seed_expense


def test_add_expense_success(logged_in_client, tmp_db_dir):
    """POST /add_expense inserts a row visible in the DB."""
    resp = seed_expense(logged_in_client)
    assert resp.status_code == 200
    assert resp.json == {"message": "Expense added successfully"}

    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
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
    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        row = conn.execute("SELECT id FROM expenses WHERE date='2025-05-01'").fetchone()
    expense_id = row[0]

    resp = logged_in_client.post(
        f"/expense/{expense_id}/edit",
        json={"column": "item", "value": "Dinner", "year": 2025},
    )
    assert resp.status_code == 200
    assert resp.json == {
        "success": True,
        "id": expense_id,
        "year": 2025,
        "moved": False,
    }

    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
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
    """POST /expense/<id>/delete soft-deletes the row (hidden from reads)."""
    seed_expense(logged_in_client)
    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        row = conn.execute("SELECT id FROM expenses WHERE date='2025-05-01'").fetchone()
    expense_id = row[0]

    resp = logged_in_client.post(f"/expense/{expense_id}/delete", json={"year": 2025})
    assert resp.status_code == 200
    assert resp.json == {
        "success": True,
        "id": expense_id,
        "type": "expense",
        "restore_url": f"/expense/{expense_id}/restore",
    }

    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM expenses WHERE id=? AND deleted_at IS NULL",
            (expense_id,),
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


def _row(tmp_db_dir, year, expense_id):
    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        return conn.execute(
            "SELECT date, item, price, currency, price_sgd FROM expenses "
            "WHERE id=? AND deleted_at IS NULL",
            (expense_id,),
        ).fetchone()


def _edit(client, expense_id, year, **fields):
    return client.post(
        f"/expense/{expense_id}/edit", json={"fields": fields, "year": year}
    )


# --- #140: price/currency edits keep price_sgd in sync --------------------


def test_edit_price_updates_price_sgd(logged_in_client, tmp_db_dir):
    """Editing the price re-runs conversion: price and price_sgd move together."""
    seed_expense(logged_in_client, price=10.0)
    resp = logged_in_client.post(
        "/expense/1/edit", json={"column": "price", "value": "50", "year": 2025}
    )
    assert resp.status_code == 200
    assert _row(tmp_db_dir, 2025, 1)[2:] == (5000, "SGD", 5000)
    # ...and aggregates (list view) see the new amount.
    page = logged_in_client.get("/expenses?year=2025").data
    assert b"50.0" in page


def test_edit_currency_reconverts(logged_in_client, tmp_db_dir, monkeypatch):
    """Changing currency converts via the same helper as add_expense."""
    seed_expense(logged_in_client, price=10.0)
    calls = []

    def fake_convert(url, cost, currency):
        calls.append((cost, currency))
        return float(cost) * 2

    monkeypatch.setattr("setup.setup_stg.get_api_url", lambda: "https://x/")
    monkeypatch.setattr("setup.setup_stg.convert_to_sgd", fake_convert)
    resp = _edit(logged_in_client, 1, 2025, currency="USD")
    assert resp.status_code == 200
    assert calls == [(10.0, "USD")]
    assert _row(tmp_db_dir, 2025, 1)[2:] == (1000, "USD", 2000)

    # A text-only edit (price/currency unchanged) does not re-convert.
    resp = _edit(
        logged_in_client, 1, 2025, item="Dinner", price="10.00", currency="USD"
    )
    assert resp.status_code == 200
    assert len(calls) == 1
    assert _row(tmp_db_dir, 2025, 1)[1:] == ("Dinner", 1000, "USD", 2000)


def test_edit_conversion_failure_is_502(logged_in_client, tmp_db_dir, monkeypatch):
    """A failed conversion leaves the row untouched and returns 502."""
    seed_expense(logged_in_client, price=10.0)
    monkeypatch.setattr("setup.setup_stg.get_api_url", lambda: "https://x/")
    monkeypatch.setattr("setup.setup_stg.convert_to_sgd", lambda u, c, cur: None)
    resp = _edit(logged_in_client, 1, 2025, price=20, currency="EUR")
    assert resp.status_code == 502
    assert _row(tmp_db_dir, 2025, 1)[2:] == (1000, "SGD", 1000)


def test_price_sgd_is_not_editable(logged_in_client, tmp_db_dir):
    """price_sgd is derived and cannot be set directly."""
    seed_expense(logged_in_client)
    resp = logged_in_client.post(
        "/expense/1/edit", json={"column": "price_sgd", "value": 1, "year": 2025}
    )
    assert resp.status_code == 400
    assert "price_sgd" in resp.json["error"]


@pytest.mark.parametrize("price", ["abc", "-1", 0, "Infinity"])
def test_edit_rejects_bad_price(logged_in_client, tmp_db_dir, price):
    """Invalid edited prices are a 400 (#143)."""
    seed_expense(logged_in_client)
    assert _edit(logged_in_client, 1, 2025, price=price).status_code == 400
    assert _row(tmp_db_dir, 2025, 1)[2] == 1000


def test_edit_rejects_bad_currency_and_empty(logged_in_client, tmp_db_dir):
    """Unsupported currency and empty edits are a 400."""
    seed_expense(logged_in_client)
    assert _edit(logged_in_client, 1, 2025, currency="XYZ").status_code == 400
    assert _edit(logged_in_client, 1, 2025).status_code == 400


# --- #141: date edits validate and move rows across year files -------------


@pytest.mark.parametrize("bad", ["2025-02-30", "05/01/2025", "", "1500-01-01"])
def test_edit_rejects_bad_date(logged_in_client, tmp_db_dir, bad):
    """Malformed or out-of-range dates are a 400 and the row is unchanged."""
    seed_expense(logged_in_client)
    resp = logged_in_client.post(
        "/expense/1/edit", json={"column": "date", "value": bad, "year": 2025}
    )
    assert resp.status_code == 400
    assert _row(tmp_db_dir, 2025, 1)[0] == "2025-05-01"


def test_edit_date_same_year(logged_in_client, tmp_db_dir):
    """A same-year date edit updates in place."""
    seed_expense(logged_in_client)
    resp = _edit(logged_in_client, 1, 2025, date="2025-12-31")
    assert resp.json == {"success": True, "id": 1, "year": 2025, "moved": False}
    assert _row(tmp_db_dir, 2025, 1)[0] == "2025-12-31"


def test_edit_date_into_other_year_keeps_row(logged_in_client, tmp_db_dir):
    """Changing the year updates the row in place: same id, listed under the
    new year (and no longer under the old one)."""
    seed_expense(logged_in_client, item="Moved", price=12.5)
    seed_expense(logged_in_client, date="2024-01-01", item="Existing")
    resp = _edit(logged_in_client, 1, 2025, date="2024-03-05", item="Moved!")
    assert resp.status_code == 200
    assert resp.json == {"success": True, "id": 1, "year": 2024, "moved": True}

    assert _row(tmp_db_dir, 2024, 1) == ("2024-03-05", "Moved!", 1250, "SGD", 1250)
    assert b"Moved!" in logged_in_client.get("/expenses?year=2024").data
    assert b"Moved!" not in logged_in_client.get("/expenses?year=2025").data
    # Further edits/deletes address it under its new year.
    assert _edit(logged_in_client, 1, 2025, item="x").status_code == 404
    resp = logged_in_client.post("/expense/1/delete", json={"year": 2024})
    assert resp.status_code == 200
    assert _row(tmp_db_dir, 2024, 1) is None


def test_edit_date_db_failure_leaves_row_unchanged(
    logged_in_client, tmp_db_dir, monkeypatch
):
    """If the UPDATE cannot run, the edit fails (500) and the row is unchanged."""
    import repository.expenses as er

    seed_expense(logged_in_client)
    real_get_db = er.get_db
    calls = {"n": 0}

    def flaky_get_db():
        conn = real_get_db()
        calls["n"] += 1
        if calls["n"] == 2:  # 1st = read the row, 2nd = the UPDATE
            conn.close()
            raise sqlite3.OperationalError("database is locked")
        return conn

    monkeypatch.setattr(er, "get_db", flaky_get_db)
    resp = _edit(logged_in_client, 1, 2025, date="2024-03-05")
    assert resp.status_code == 500
    assert _row(tmp_db_dir, 2025, 1)[0] == "2025-05-01"
