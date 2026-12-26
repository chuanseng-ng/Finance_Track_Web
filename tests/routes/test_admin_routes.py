"""Integration tests for admin routes against a real SQLite DB."""

import sqlite3
from contextlib import closing
from unittest.mock import patch

from tests.routes.conftest import seed_expense


def test_file_not_found(monkeypatch):
    """get_admin_credentials returns (None, None) when config is missing."""
    import routes.admin_routes as admin_routes

    for name in ("FINANCE_ADMIN_USERNAME", "FINANCE_ADMIN_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("FINANCE_ADMIN_PASSWORD_HASH", raising=False)
    monkeypatch.setattr(admin_routes, "_CREDENTIALS_CACHE", {})
    with patch("builtins.open", side_effect=FileNotFoundError):
        username, password_hash = admin_routes.get_admin_credentials()
    assert username is None
    assert password_hash is None


@patch("routes.admin_routes.get_admin_credentials", return_value=("admin", "hashed"))
@patch("routes.admin_routes.check_password_hash", return_value=True)
def test_login_success(mock_hash, mock_creds, client):
    """POST /admin/login with valid credentials redirects to /admin/dashboard."""
    response = client.post(
        "/admin/login", data={"username": "admin", "password": "pass"}
    )
    assert response.status_code == 302
    assert response.location.endswith("/admin/dashboard")

    with client.session_transaction() as sess:
        assert sess.get("admin_logged_in") is True


@patch("routes.admin_routes.get_admin_credentials", return_value=("admin", "hashed"))
@patch("routes.admin_routes.check_password_hash", return_value=False)
def test_login_failure(mock_hash, mock_creds, client):
    """POST /admin/login with wrong password stays on login page."""
    response = client.post(
        "/admin/login", data={"username": "admin", "password": "wrong"}
    )
    assert response.status_code == 200
    assert b"Invalid username or password." in response.data


@patch("routes.admin_routes.get_admin_credentials", return_value=(None, None))
def test_login_unconfigured_creds(mock_creds, client):
    """POST /admin/login when credentials not configured returns 503."""
    response = client.post("/admin/login", data={"username": "any", "password": "any"})
    assert response.status_code == 503
    assert b"Admin credentials are not configured" in response.data


def test_logout(admin_client):
    """GET /admin/logout pops admin_logged_in from session."""
    response = admin_client.get("/admin/logout")
    assert response.status_code == 302

    with admin_client.session_transaction() as sess:
        assert not sess.get("admin_logged_in")


def test_dashboard_access(admin_client):
    """GET /admin/dashboard when logged in renders the dashboard."""
    response = admin_client.get("/admin/dashboard")
    assert response.status_code == 200
    assert b"Admin Dashboard" in response.data


def test_dashboard_redirect_unauthenticated(client):
    """GET /admin/dashboard with no session redirects to app login."""
    response = client.get("/admin/dashboard", follow_redirects=True)
    assert response.status_code == 200
    assert b"Login" in response.data


def test_dashboard_redirect_no_admin(logged_in_client):
    """GET /admin/dashboard with app login but no admin session redirects to login."""
    response = logged_in_client.get("/admin/dashboard", follow_redirects=True)
    assert response.status_code == 200
    assert b"Please log in to access the admin dashboard." in response.data


def test_edit_table_without_login(logged_in_client):
    """GET /admin/edit_table without admin session redirects to admin login."""
    response = logged_in_client.get("/admin/edit_table", follow_redirects=True)
    assert response.status_code == 200
    assert b"Please log in to access the admin dashboard" in response.data


def test_edit_table_missing_params(admin_client):
    """GET /admin/edit_table without query params renders date-range picker."""
    response = admin_client.get("/admin/edit_table")
    assert response.status_code == 200
    assert b"Select Date Range" in response.data


def test_edit_table_invalid_year(admin_client):
    """GET /admin/edit_table with non-numeric year redirects gracefully."""
    response = admin_client.get(
        "/admin/edit_table?year=abc&start_date=2025-01-01&end_date=2025-12-31",
        follow_redirects=True,
    )
    assert response.status_code == 200


def test_edit_table_get_success(admin_client, tmp_db_dir):
    """GET /admin/edit_table with valid params shows seeded expense data."""
    seed_expense(admin_client, date="2025-05-01", item="Lunch")

    response = admin_client.get(
        "/admin/edit_table?year=2025&start_date=2025-01-01&end_date=2025-12-31"
    )
    assert response.status_code == 200
    assert b"Edit Table for Year 2025" in response.data
    assert b"Lunch" in response.data


def test_edit_table_post_success(admin_client, tmp_db_dir):
    """POST /admin/edit_table updates the field and the change is in the DB."""
    seed_expense(admin_client, date="2025-05-01", item="Lunch")
    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        row = conn.execute("SELECT id FROM expenses WHERE date='2025-05-01'").fetchone()
    expense_id = row[0]

    response = admin_client.post(
        "/admin/edit_table?year=2025&start_date=2025-01-01&end_date=2025-12-31",
        data={"id": expense_id, "column": "item", "value": "Dinner"},
    )
    assert response.status_code == 200

    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        updated = conn.execute(
            "SELECT item FROM expenses WHERE id=?", (expense_id,)
        ).fetchone()
    assert updated[0] == "Dinner"


def test_edit_table_post_invalid_column(admin_client):
    """POST /admin/edit_table with disallowed column name returns 400."""
    response = admin_client.post(
        "/admin/edit_table?year=2025&start_date=2025-01-01&end_date=2025-12-31",
        data={"id": 1, "column": "price_sgd", "value": "0"},
    )
    assert response.status_code == 400


@patch("repository.expenses.read_db", side_effect=sqlite3.Error("Mocked DB error"))
def test_edit_table_db_error(mock_get_db, admin_client):
    """GET /admin/edit_table redirects when DB connection fails."""
    response = admin_client.get(
        "/admin/edit_table?year=2025&start_date=2025-01-01&end_date=2025-12-31",
        follow_redirects=True,
    )
    assert response.status_code == 200


# --- shared edit path (same whitelist/validation as /expense/<id>/edit) ------

_EDIT_URL = "/admin/edit_table?year=2025&start_date=2025-01-01&end_date=2025-12-31"


def _admin_row(tmp_db_dir, year, expense_id):
    with closing(sqlite3.connect(str(tmp_db_dir / "finance.db"))) as conn:
        return conn.execute(
            "SELECT date, item, price, price_sgd FROM expenses WHERE id = ?",
            (expense_id,),
        ).fetchone()


def test_edit_table_json_row_edit_is_atomic(admin_client, tmp_db_dir):
    """A JSON {id, fields} edit updates several columns at once."""
    seed_expense(admin_client, date="2025-05-01", item="Lunch", price=10.0)
    response = admin_client.post(
        _EDIT_URL,
        json={"id": 1, "fields": {"item": " Dinner ", "price": "12.5"}},
    )
    assert response.status_code == 200
    assert response.json == {"success": True, "id": 1, "year": 2025, "moved": False}
    assert _admin_row(tmp_db_dir, 2025, 1) == ("2025-05-01", "Dinner", 1250, 1250)


def test_edit_table_date_edit_changes_year(admin_client, tmp_db_dir):
    """An admin date edit into another year keeps the row (same id), like the
    list view, and reports the new year so the grid drops it."""
    seed_expense(admin_client, date="2025-05-01", item="Lunch")
    response = admin_client.post(
        _EDIT_URL, data={"id": 1, "column": "date", "value": "2024-12-31"}
    )
    assert response.json == {"success": True, "id": 1, "year": 2024, "moved": True}
    assert _admin_row(tmp_db_dir, 2024, 1)[0] == "2024-12-31"
    listing = admin_client.get(_EDIT_URL)
    assert b"2024-12-31" not in listing.data


def test_edit_table_rejects_id_and_bad_values(admin_client, tmp_db_dir):
    """id is not editable; bad ids, dates and missing rows are reported."""
    seed_expense(admin_client, date="2025-05-01")
    resp = admin_client.post(_EDIT_URL, data={"id": 1, "column": "id", "value": "7"})
    assert resp.status_code == 400
    resp = admin_client.post(
        _EDIT_URL, data={"id": "x", "column": "item", "value": "a"}
    )
    assert resp.status_code == 400
    assert resp.json["error"] == "Invalid record id."
    resp = admin_client.post(
        _EDIT_URL, data={"id": 1, "column": "date", "value": "not-a-date"}
    )
    assert resp.status_code == 400
    resp = admin_client.post(_EDIT_URL, data={"id": 99, "column": "item", "value": "a"})
    assert resp.status_code == 404
    assert _admin_row(tmp_db_dir, 2025, 1)[0] == "2025-05-01"


def test_edit_table_conversion_failure(admin_client, tmp_db_dir, monkeypatch):
    """A failed re-conversion is a 502 with success False."""
    seed_expense(admin_client, date="2025-05-01")
    monkeypatch.setattr("setup.setup_stg.to_sgd", lambda *_: None)
    resp = admin_client.post(
        _EDIT_URL, data={"id": 1, "column": "currency", "value": "EUR"}
    )
    assert resp.status_code == 502
    assert resp.json["success"] is False


def test_edit_table_db_error_on_edit(admin_client, tmp_db_dir, monkeypatch):
    """A DB error while editing returns success False without crashing."""
    seed_expense(admin_client, date="2025-05-01")

    def broken(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr("repository.expenses.edit_expense", broken)
    resp = admin_client.post(_EDIT_URL, data={"id": 1, "column": "item", "value": "a"})
    assert resp.json == {"success": False, "error": "An internal error occurred."}


def test_edit_table_get_marks_only_whitelisted_cells_editable(admin_client):
    """id and price_sgd cells are rendered read-only in the admin grid."""
    seed_expense(admin_client, date="2025-05-01")
    page = admin_client.get(_EDIT_URL).data.decode()
    assert 'contenteditable="true" data-id="1" data-column="item"' in page
    assert 'contenteditable="true" data-id="1" data-column="id"' not in page
    assert 'contenteditable="true" data-id="1" data-column="price_sgd"' not in page


def test_upload_page_sends_admin_login_back_to_it(logged_in_client):
    """A non-admin opening /upload_excel is sent to admin login with next."""
    resp = logged_in_client.get("/upload_excel")
    assert resp.status_code == 302
    assert resp.location.endswith("/admin/login?next=/upload_excel")
    page = logged_in_client.get(resp.location).get_data(as_text=True)
    assert 'name="next" value="/upload_excel"' in page


def test_upload_fix_post_sends_admin_login_to_upload_page(logged_in_client):
    """POST-only import steps return to the upload page, not to themselves."""
    resp = logged_in_client.post("/upload_excel/cancel")
    assert resp.location.endswith("/admin/login?next=/upload_excel")


def test_edit_table_next_keeps_query_string(logged_in_client):
    resp = logged_in_client.get("/admin/edit_table?year=2025")
    assert "next=/admin/edit_table?year%3D2025" in resp.location


@patch("routes.admin_routes.get_admin_credentials", return_value=("admin", "hashed"))
@patch("routes.admin_routes.check_password_hash", return_value=True)
def test_login_success_returns_to_next(mock_hash, mock_creds, client):
    """A successful admin login goes back to the page that asked for it."""
    resp = client.post(
        "/admin/login",
        data={"username": "admin", "password": "pass", "next": "/upload_excel"},
    )
    assert resp.status_code == 302
    assert resp.location.endswith("/upload_excel")


@patch("routes.admin_routes.get_admin_credentials", return_value=("admin", "hashed"))
@patch("routes.admin_routes.check_password_hash", return_value=True)
def test_login_ignores_offsite_next(mock_hash, mock_creds, client):
    """An off-site next falls back to the admin dashboard (open-redirect guard)."""
    resp = client.post(
        "/admin/login",
        data={"username": "admin", "password": "pass", "next": "//evil.example/x"},
    )
    assert resp.location.endswith("/admin/dashboard")


def test_admin_login_page_when_already_admin_moves_on(admin_client):
    assert admin_client.get("/admin/login").location.endswith("/admin/dashboard")
    resp = admin_client.get("/admin/login?next=/upload_excel")
    assert resp.location.endswith("/upload_excel")
