"""Integration tests for recurring expense routes against a real SQLite DB."""

import sqlite3
from contextlib import closing
from datetime import date, timedelta

from tests.routes.conftest import seed_recurring


def _recurring_row(tmp_db_dir, year=2025):
    """Return (id, end_date, ori_price, currency, price_sgd) for the single row."""
    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        return conn.execute(
            "SELECT id, end_date, ori_price, currency, price_sgd"
            " FROM recurring_expenses WHERE deleted_at IS NULL"
        ).fetchone()


def test_add_recurring_success(logged_in_client, tmp_db_dir):
    """POST /add_recurring inserts a row visible in the DB."""
    resp = seed_recurring(logged_in_client)
    assert resp.status_code == 200
    assert resp.json == {"message": "Recurring expense added successfully"}

    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        row = conn.execute(
            "SELECT category, item FROM recurring_expenses"
            " WHERE start_date='2025-01-01'"
        ).fetchone()
    assert row == ("Subscription", "Service")


def test_add_recurring_missing_end_date(logged_in_client, tmp_db_dir):
    """Without end_date the row is open-ended, stored as '' for the dashboard."""
    resp = seed_recurring(logged_in_client, end_date=None)
    assert resp.status_code == 200

    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        row = conn.execute(
            "SELECT end_date FROM recurring_expenses WHERE start_date='2025-01-01'"
        ).fetchone()
    assert row == ("",)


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
        "repository.recurring.get_db",
        side_effect=_sqlite3.DatabaseError("Mocked DB error"),
    ):
        resp = seed_recurring(logged_in_client)
    assert resp.status_code == 500
    assert "An internal error has occurred!" in resp.json["error"]


def _edit_payload(**overrides):
    """Full edit body with sensible defaults; override individual fields."""
    payload = {
        "year": 2025,
        "end_date": "2025-12-31",
        "category": "Subscription",
        "item": "Service",
        "location": "Online",
        "price": 10.0,
        "currency": "SGD",
    }
    payload.update(overrides)
    return payload


def test_edit_recurring_success(logged_in_client, tmp_db_dir):
    """Editing amount + end_date updates ori_price and re-amortizes price_sgd."""
    seed_recurring(logged_in_client)  # 2025-01-01 .. 2025-12-31, price 10
    rec_id = _recurring_row(tmp_db_dir)[0]

    resp = logged_in_client.post(
        f"/recurring/{rec_id}/edit",
        json=_edit_payload(price=120.0, end_date="2025-12-31"),
    )
    assert resp.status_code == 200
    assert resp.json == {"success": True}

    _, end_date, ori_price, _, price_sgd = _recurring_row(tmp_db_dir)
    assert end_date == "2025-12-31"
    # Money is stored as integer cents: 120.00 -> 12000.
    assert ori_price == 12000
    # 12 inclusive months -> monthly = 120 / 12 = 10.00 -> 1000 cents.
    assert price_sgd == 1000


def test_edit_recurring_reamortizes_on_end_date(logged_in_client, tmp_db_dir):
    """Adding an end_date to an open-ended row shrinks the monthly amount."""
    seed_recurring(logged_in_client, end_date=None, price=60.0)
    rec_id, _, _, _, price_sgd = _recurring_row(tmp_db_dir)
    assert price_sgd == 6000  # open-ended: full 60.00 monthly -> 6000 cents

    resp = logged_in_client.post(
        f"/recurring/{rec_id}/edit",
        json=_edit_payload(price=60.0, end_date="2025-12-31"),
    )
    assert resp.status_code == 200
    assert _recurring_row(tmp_db_dir)[4] == 500  # 60 / 12 = 5.00 -> 500 cents


def test_edit_recurring_clears_end_date_to_empty_string(logged_in_client, tmp_db_dir):
    """Clearing the end_date stores '' (not NULL) and restores the full monthly."""
    seed_recurring(logged_in_client, price=60.0)  # ends 2025-12-31
    rec_id = _recurring_row(tmp_db_dir)[0]

    resp = logged_in_client.post(
        f"/recurring/{rec_id}/edit",
        json=_edit_payload(price=60.0, end_date=""),
    )
    assert resp.status_code == 200

    _, end_date, _, _, price_sgd = _recurring_row(tmp_db_dir)
    assert end_date == ""
    assert price_sgd == 6000


def test_edit_recurring_invalid_currency(logged_in_client, tmp_db_dir):
    """Editing with an unsupported currency returns 400."""
    seed_recurring(logged_in_client)
    rec_id = _recurring_row(tmp_db_dir)[0]
    resp = logged_in_client.post(
        f"/recurring/{rec_id}/edit", json=_edit_payload(currency="XYZ")
    )
    assert resp.status_code == 400
    assert "Unsupported currency code" in resp.json["error"]


def test_edit_recurring_missing_year(logged_in_client, tmp_db_dir):
    """Editing without a year returns 400."""
    seed_recurring(logged_in_client)
    rec_id = _recurring_row(tmp_db_dir)[0]
    payload = _edit_payload()
    del payload["year"]
    resp = logged_in_client.post(f"/recurring/{rec_id}/edit", json=payload)
    assert resp.status_code == 400
    assert "Missing year" in resp.json["error"]


def test_edit_recurring_not_found(logged_in_client):
    """Editing a non-existent id returns 404."""
    resp = logged_in_client.post("/recurring/999/edit", json=_edit_payload())
    assert resp.status_code == 404


def test_edit_recurring_no_json(logged_in_client):
    """Editing with no JSON body returns 400."""
    resp = logged_in_client.post("/recurring/1/edit", data="not json")
    assert resp.status_code == 400


def test_delete_recurring_success(logged_in_client, tmp_db_dir):
    """Deleting a recurring expense soft-deletes it (hidden, restorable)."""
    seed_recurring(logged_in_client)
    rec_id = _recurring_row(tmp_db_dir)[0]

    resp = logged_in_client.post(f"/recurring/{rec_id}/delete", json={"year": 2025})
    assert resp.status_code == 200
    assert resp.json == {
        "success": True,
        "id": rec_id,
        "type": "recurring",
        "restore_url": f"/recurring/{rec_id}/restore",
    }
    assert _recurring_row(tmp_db_dir) is None


def test_delete_recurring_not_found(logged_in_client):
    """Deleting a non-existent id returns 404."""
    resp = logged_in_client.post("/recurring/999/delete", json={"year": 2025})
    assert resp.status_code == 404


def test_recurring_list_view(logged_in_client):
    """GET /recurring renders the management page with seeded rows."""
    seed_recurring(logged_in_client, end_date="")
    resp = logged_in_client.get("/recurring")
    assert resp.status_code == 200
    assert b"Service" in resp.data
    assert b"Active Recurring Expenses" in resp.data


def test_recurring_list_hides_rows_that_ended_before_today(logged_in_client):
    """Ended rows are hidden (with a count and a link); ?show=all lists them."""
    today = date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    seed_recurring(
        logged_in_client, start_date="2020-01-01", end_date=yesterday, item="Gone"
    )
    seed_recurring(
        logged_in_client,
        start_date="2020-01-01",
        end_date=today.isoformat(),
        item="LastDay",
    )
    seed_recurring(
        logged_in_client, start_date="2020-01-01", end_date="", item="Ongoing"
    )

    page = logged_in_client.get("/recurring").get_data(as_text=True)
    assert "LastDay" in page  # ends today: still shown
    assert "Ongoing" in page  # open-ended
    assert "Gone" not in page
    assert "1 that ended before today is hidden" in page
    assert "/recurring?show=all" in page

    page = logged_in_client.get("/recurring?show=all").get_data(as_text=True)
    assert all(item in page for item in ("Gone", "LastDay", "Ongoing"))
    assert "All Recurring Expenses" in page
    assert "Hide ended ones" in page
