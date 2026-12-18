"""Integration tests for index routes against a real SQLite DB."""

import io
from datetime import date
from unittest.mock import patch

import pandas as pd
import pytest

from tests.routes.conftest import seed_budget, seed_expense

_YEAR = date.today().year
_MONTH = f"{date.today().month:02d}"


def test_index_success(logged_in_client):
    """GET / renders the dashboard with a real (empty) DB."""
    response = logged_in_client.get("/")
    assert response.status_code == 200
    assert b"Expense Tracker" in response.data


def test_index_with_data(logged_in_client, tmp_db_dir):
    """GET / renders the dashboard after seeding an expense for the current month."""
    seed_expense(logged_in_client, date=f"{_YEAR}-{_MONTH}-01", price=50.0)
    response = logged_in_client.get("/")
    assert response.status_code == 200
    assert b"Expense Tracker" in response.data


def test_index_sgd_only_hides_breakdown(logged_in_client, tmp_db_dir):
    """With only SGD expenses, the per-currency breakdown list is not rendered."""
    seed_expense(
        logged_in_client,
        date=f"{_YEAR}-{_MONTH}-01",
        price=25.0,
        currency="SGD",
    )
    response = logged_in_client.get("/")
    assert response.status_code == 200
    # The breakdown list uses the rightwards arrow glyph; absent for SGD-only.
    assert b"&rarr; SGD" not in response.data
    assert b"\xe2\x86\x92 SGD" not in response.data


def test_index_multi_currency_shows_breakdown(logged_in_client, tmp_db_dir):
    """Mixed currencies render per-currency lines under the SGD spending total."""
    seed_expense(
        logged_in_client,
        date=f"{_YEAR}-{_MONTH}-02",
        price=8000.0,
        currency="JPY",
    )
    seed_expense(
        logged_in_client,
        date=f"{_YEAR}-{_MONTH}-03",
        price=25.0,
        currency="SGD",
    )
    response = logged_in_client.get("/")
    assert response.status_code == 200
    body = response.data
    # Both currency codes appear in the rendered breakdown.
    assert b"JPY" in body
    assert b"SGD 25.00" in body or b"SGD 8025.00" in body


@patch("routes.index_routes.get_smtp_config", return_value=None)
@patch("routes.index_routes.get_budget_alert_threshold", return_value=90.0)
def test_index_budget_alert_over_threshold(mock_thresh, mock_smtp, logged_in_client):
    """A category over the threshold renders the budget-alert banner."""
    seed_budget(logged_in_client, category="Food", monthly_amount=100.0, year=_YEAR)
    seed_expense(
        logged_in_client, date=f"{_YEAR}-{_MONTH}-01", category="Food", price=95.0
    )
    response = logged_in_client.get("/")
    assert response.status_code == 200
    assert b"<strong>Budget alert:</strong>" in response.data
    assert b"Food" in response.data


@patch("routes.index_routes.get_smtp_config", return_value=None)
@patch("routes.index_routes.get_budget_alert_threshold", return_value=90.0)
def test_index_no_alert_under_threshold(mock_thresh, mock_smtp, logged_in_client):
    """A category under the threshold renders no budget-alert banner."""
    seed_budget(logged_in_client, category="Food", monthly_amount=100.0, year=_YEAR)
    seed_expense(
        logged_in_client, date=f"{_YEAR}-{_MONTH}-01", category="Food", price=50.0
    )
    response = logged_in_client.get("/")
    assert response.status_code == 200
    assert b"<strong>Budget alert:</strong>" not in response.data


@patch("routes.index_routes.get_smtp_config", return_value=None)
@patch("routes.index_routes.get_budget_alert_threshold", return_value=40.0)
def test_index_alert_threshold_configurable(mock_thresh, mock_smtp, logged_in_client):
    """Lowering the threshold makes the same spend trigger an alert."""
    seed_budget(logged_in_client, category="Food", monthly_amount=100.0, year=_YEAR)
    seed_expense(
        logged_in_client, date=f"{_YEAR}-{_MONTH}-01", category="Food", price=50.0
    )
    response = logged_in_client.get("/")
    assert response.status_code == 200
    assert b"<strong>Budget alert:</strong>" in response.data


@patch("routes.index_routes.send_budget_alert_email", return_value=True)
@patch(
    "routes.index_routes.get_smtp_config",
    return_value={"host": "smtp.example.com", "port": 25},
)
@patch("routes.index_routes.get_budget_alert_threshold", return_value=90.0)
def test_index_alert_email_sent_once(
    mock_thresh, mock_smtp, mock_send, logged_in_client
):
    """Email is sent on first over-threshold load and deduped on the next."""
    seed_budget(logged_in_client, category="Food", monthly_amount=100.0, year=_YEAR)
    seed_expense(
        logged_in_client, date=f"{_YEAR}-{_MONTH}-01", category="Food", price=95.0
    )
    logged_in_client.get("/")
    logged_in_client.get("/")
    assert mock_send.call_count == 1
    sent_alerts = mock_send.call_args.args[0]
    assert sent_alerts[0]["category"] == "Food"


@patch("routes.index_routes.send_budget_alert_email")
@patch("routes.index_routes.get_smtp_config", return_value=None)
@patch("routes.index_routes.get_budget_alert_threshold", return_value=90.0)
def test_index_alert_no_email_when_smtp_disabled(
    mock_thresh, mock_smtp, mock_send, logged_in_client
):
    """No email is attempted when SMTP is not configured."""
    seed_budget(logged_in_client, category="Food", monthly_amount=100.0, year=_YEAR)
    seed_expense(
        logged_in_client, date=f"{_YEAR}-{_MONTH}-01", category="Food", price=95.0
    )
    response = logged_in_client.get("/")
    assert response.status_code == 200
    mock_send.assert_not_called()


def test_index_unauthenticated(client):
    """GET / without authentication redirects to /login."""
    response = client.get("/")
    assert response.status_code == 302
    assert "/login" in response.location


def _xlsx_bytes():
    """Minimal workbook with one monthly sheet in the legacy layout."""
    buf = io.BytesIO()
    month = {
        "Date": [None, "Date", "2025-05-01"],
        "Category": [None, "Category", "Food"],
        "Item": [None, "Item", "Uploaded Lunch"],
        "Location": [None, "Location", "Cafe"],
        "Price": [None, "Price", 12.5],
        "Remarks": [None, "Remarks", None],
    }
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame(month).to_excel(writer, sheet_name="May", index=False)
    return buf.getvalue()


def _upload(client, content, filename="book.xlsx", year="2025"):
    return client.post(
        "/upload_excel",
        data={"excel_file": (io.BytesIO(content), filename), "year": year},
        content_type="multipart/form-data",
    )


def test_upload_excel_get(admin_client):
    """GET /upload_excel renders a multipart file-upload form."""
    response = admin_client.get("/upload_excel")
    assert response.status_code == 200
    assert b"Upload Excel File" in response.data
    assert b'type="file"' in response.data
    assert b'enctype="multipart/form-data"' in response.data
    assert b'name="csrf_token"' in response.data
    assert b"excel_path" not in response.data


@pytest.mark.parametrize("method", ["get", "post"])
def test_upload_excel_requires_admin(logged_in_client, method):
    """A non-admin session is sent to the admin login."""
    response = getattr(logged_in_client, method)("/upload_excel")
    assert response.status_code == 302
    assert "/admin/login" in response.location


def test_upload_excel_imports_rows(admin_client):
    """A valid .xlsx upload is parsed from memory and imported."""
    response = _upload(admin_client, _xlsx_bytes())
    assert response.status_code == 302
    assert response.location == "/"
    listing = admin_client.get("/expenses?year=2025")
    assert b"Uploaded Lunch" in listing.data


@patch("routes.index_routes.update_database_from_excel")
def test_upload_excel_passes_file_object_not_path(mock_update, admin_client):
    """The importer receives an in-memory file object, never a path string."""
    _upload(admin_client, _xlsx_bytes())
    source, year = mock_update.call_args.args
    assert isinstance(source, io.BytesIO)
    assert year == 2025


@patch("routes.index_routes.update_database_from_excel")
def test_upload_excel_ignores_server_path_field(mock_update, admin_client):
    """The legacy excel_path field is no longer honoured."""
    response = admin_client.post(
        "/upload_excel",
        data={"excel_path": "/etc/passwd", "year": "2025"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Please choose an .xlsx file" in response.data
    mock_update.assert_not_called()


@pytest.mark.parametrize("filename", ["book.xls", "book.csv", "book.xlsx.exe"])
@patch("routes.index_routes.update_database_from_excel")
def test_upload_excel_rejects_non_xlsx_extension(mock_update, admin_client, filename):
    """Only .xlsx filenames are accepted."""
    response = _upload(admin_client, _xlsx_bytes(), filename=filename)
    assert response.status_code == 302
    mock_update.assert_not_called()


@patch("routes.index_routes.update_database_from_excel")
def test_upload_excel_rejects_non_zip_content(mock_update, admin_client):
    """A .xlsx name with non-workbook content is rejected before parsing."""
    response = _upload(admin_client, b"not a workbook at all")
    assert response.status_code == 302
    mock_update.assert_not_called()


def test_upload_excel_corrupt_workbook_is_reported(admin_client):
    """A zip that is not a workbook fails cleanly without a 500."""
    response = _upload(admin_client, b"PK\x03\x04garbage")
    assert response.status_code == 302
    page = admin_client.get("/upload_excel")
    assert b"Import failed" in page.data


def test_upload_excel_too_large_returns_friendly_413(app, admin_client):
    """Bodies over MAX_CONTENT_LENGTH get a 413 page, not a crash."""
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
    body = b"PK\x03\x04" + b"0" * (2 * 1024 * 1024)
    # The test client spools a >500 KB request body to a temp file and only
    # closes it with the response when follow_redirects=True (the 413 is not
    # a redirect, so the final response is this one).
    with admin_client.post(
        "/upload_excel",
        data={"excel_file": (io.BytesIO(body), "book.xlsx"), "year": "2025"},
        content_type="multipart/form-data",
        follow_redirects=True,
    ) as response:
        assert response.status_code == 413
        assert b"The file is too large" in response.data


def test_max_content_length_configured(app):
    """The app caps request bodies at 10 MB."""
    assert app.config["MAX_CONTENT_LENGTH"] == 10 * 1024 * 1024


@pytest.mark.parametrize("year", ["", "abc", "99"])
@patch("routes.index_routes.update_database_from_excel")
def test_upload_excel_invalid_year(mock_update, admin_client, year):
    """Missing or non-4-digit years redirect back without importing."""
    response = _upload(admin_client, _xlsx_bytes(), year=year)
    assert response.status_code == 302
    mock_update.assert_not_called()


def test_expenses_list_empty(logged_in_client):
    """GET /expenses?year=2025 with no data shows the no-match message."""
    response = logged_in_client.get("/expenses?year=2025")
    assert response.status_code == 200
    assert b"No expenses match" in response.data


def test_expenses_list_with_rows(logged_in_client):
    """GET /expenses after seeding shows the seeded expense."""
    seed_expense(logged_in_client, date="2025-05-01", item="Lunch")
    response = logged_in_client.get("/expenses?year=2025")
    assert response.status_code == 200
    assert b"Lunch" in response.data


def test_expenses_list_pagination(logged_in_client):
    """GET /expenses page=2 when more than 20 rows exist shows later items."""
    for i in range(1, 26):
        seed_expense(
            logged_in_client,
            date=f"2025-01-{i:02d}",
            item=f"item{i:02d}",
        )
    response = logged_in_client.get("/expenses?year=2025&page=2")
    assert response.status_code == 200
    assert b"Expense List" in response.data


def test_expenses_list_invalid_year(logged_in_client):
    """GET /expenses?year=abc redirects rather than crashing."""
    response = logged_in_client.get("/expenses?year=abc", follow_redirects=True)
    assert response.status_code == 200


def _insert_raw_expense(year_file, expense_date, cents, category="Food"):
    """Insert directly into a year file, bypassing the routes (e.g. a misfiled
    row from an Excel import or an old cross-year edit)."""
    from contextlib import closing

    from setup.setup_db import get_db

    with closing(get_db(year_file)) as conn:
        conn.execute(
            "INSERT INTO expenses (date, category, item, location, price, "
            "currency, price_sgd) VALUES (?, ?, 'x', 'y', ?, 'SGD', ?)",
            (expense_date, category, cents, cents),
        )
        conn.commit()


def test_index_month_queries_filter_by_year(logged_in_client):
    """A wrong-year row in the current year's file (same month number) must not
    be counted in this month's spend (#145)."""
    _insert_raw_expense(_YEAR, f"{_YEAR}-{_MONTH}-02", 1234)
    _insert_raw_expense(_YEAR, f"{_YEAR - 1}-{_MONTH}-02", 999999, category="Ghost")
    response = logged_in_client.get("/")
    assert response.status_code == 200
    assert b'<span class="metric-unit">SGD</span>12.34' in response.data
    assert b"Ghost" not in response.data


def test_oversized_request_elsewhere_gets_plain_413(app, logged_in_client):
    """The 413 handler only renders the upload page for the upload endpoint."""
    app.config["MAX_CONTENT_LENGTH"] = 1024
    response = logged_in_client.post(
        "/add_expense", data=b"x" * 4096, content_type="application/json"
    )
    assert response.status_code == 413
