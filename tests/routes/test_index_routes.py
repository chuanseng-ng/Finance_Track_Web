"""Integration tests for index routes against a real SQLite DB."""

import io
from datetime import date
from unittest.mock import patch

import pandas as pd
import pytest

from setup.setup_db import get_db
from tests.routes.conftest import seed_budget, seed_expense, seed_recurring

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
    # The foreign amount is listed; the SGD one is not repeated as "SGD -> SGD".
    assert b"JPY 8000.00" in body
    assert b"<dt>SGD " not in body


def test_index_recurring_is_listed_apart_from_everyday(logged_in_client, tmp_db_dir):
    """A recurring row shows its monthly share on its own line and chart slice."""
    seed_expense(logged_in_client, date=f"{_YEAR}-{_MONTH}-01", price=25.0)
    # 1200 over the 12 months of this year: 100 a month.
    seed_recurring(
        logged_in_client,
        start_date=f"{_YEAR}-01-01",
        end_date=f"{_YEAR}-12-31",
        category="Insurance",
        price=1200.0,
    )
    body = logged_in_client.get("/").get_data(as_text=True)
    assert "Everyday expenses" in body
    assert "Recurring (this month)" in body
    assert "SGD 100.00" in body
    # The whole-span total is not mixed into this month's figures.
    assert "1200.00" not in body
    assert "SGD 1225.00" not in body
    assert "Insurance (recurring)" in body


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


def _upload(client, content, filename="book.xlsx", **extra):
    return client.post(
        "/upload_excel",
        data={"excel_file": (io.BytesIO(content), filename), **extra},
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
    # The single finance.db needs no year: rows carry their own dates.
    assert b'name="year"' not in response.data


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
    (source,) = mock_update.call_args.args
    assert isinstance(source, io.BytesIO)


@patch("routes.index_routes.update_database_from_excel")
def test_upload_excel_ignores_server_path_field(mock_update, admin_client):
    """The legacy excel_path field is no longer honoured."""
    response = admin_client.post(
        "/upload_excel",
        data={"excel_path": "/etc/passwd"},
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
        data={"excel_file": (io.BytesIO(body), "book.xlsx")},
        content_type="multipart/form-data",
        follow_redirects=True,
    ) as response:
        assert response.status_code == 413
        assert b"The file is too large" in response.data


def test_max_content_length_configured(app):
    """The app caps request bodies at 10 MB."""
    assert app.config["MAX_CONTENT_LENGTH"] == 10 * 1024 * 1024


@pytest.mark.parametrize("year", ["", "abc", "99", "2025"])
@patch("routes.index_routes.update_database_from_excel")
def test_upload_excel_ignores_legacy_year_field(mock_update, admin_client, year):
    """A year sent by an old form or client is ignored, valid or not."""
    response = _upload(admin_client, _xlsx_bytes(), year=year)
    assert response.status_code == 302
    assert response.location == "/"
    mock_update.assert_called_once()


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


def test_expenses_list_amount_shows_conversion_only_for_other_currencies(
    logged_in_client,
):
    """SGD rows show the amount once; other currencies show original then SGD."""
    seed_expense(logged_in_client, item="Kopi", price=1.8, currency="SGD")
    seed_expense(logged_in_client, item="Ramen", price=1200, currency="JPY")
    page = logged_in_client.get("/expenses?year=2025").get_data(as_text=True)
    assert page.count('class="cell-original cell-sub"') == 1
    assert '<span class="cell-currency">JPY</span>' in page
    assert '<span class="cell-currency">SGD</span>' not in page
    assert page.count('class="cell-sgd"') == 2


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


def _insert_raw_expense(expense_date, cents, category="Food"):
    """Insert directly into the DB, bypassing the routes."""
    from contextlib import closing

    from setup.setup_db import get_db

    with closing(get_db()) as conn:
        conn.execute(
            "INSERT INTO expenses (date, category, item, location, price, "
            "currency, price_sgd) VALUES (?, ?, 'x', 'y', ?, 'SGD', ?)",
            (expense_date, category, cents, cents),
        )
        conn.commit()


def test_index_month_queries_filter_by_year(logged_in_client):
    """Last year's row with the same month number must not be counted in this
    month's spend (#145)."""
    _insert_raw_expense(f"{_YEAR}-{_MONTH}-02", 1234)
    _insert_raw_expense(f"{_YEAR - 1}-{_MONTH}-02", 999999, category="Ghost")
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


def _blank_price_xlsx():
    """One priced row and one with a blank Price (legacy layout)."""
    buf = io.BytesIO()
    month = {
        "Date": [None, "Date", "2025-05-01", "2025-05-02"],
        "Category": [None, "Category", "Food", "Food"],
        "Item": [None, "Item", "Lunch", "Dinner"],
        "Location": [None, "Location", "Cafe", "Hawker"],
        "Price": [None, "Price", 12.5, None],
        "Remarks": [None, "Remarks", None, None],
    }
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame(month).to_excel(writer, sheet_name="May", index=False)
    return buf.getvalue()


def _expense_items():
    conn = get_db()
    try:
        return conn.execute(
            "SELECT item, price_sgd FROM expenses ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


def _pending_files(tmp_db_dir):
    return list((tmp_db_dir / "pending_uploads").glob("*.xlsx"))


def test_upload_with_blank_price_asks_for_it(admin_client, tmp_db_dir):
    """A blank Price imports nothing and shows the row with a price box."""
    response = _upload(admin_client, _blank_price_xlsx())
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "Fill in missing prices" in page
    assert "nothing has been" in page
    assert "Dinner" in page and 'name="price_0"' in page
    assert "Lunch" not in page
    assert _expense_items() == []
    assert len(_pending_files(tmp_db_dir)) == 1


def test_fix_imports_with_typed_prices(admin_client, tmp_db_dir):
    _upload(admin_client, _blank_price_xlsx())
    response = admin_client.post("/upload_excel/fix", data={"price_0": "8.20"})
    assert response.status_code == 302
    assert response.location.endswith("/upload_excel")
    assert _expense_items() == [("Lunch", 1250), ("Dinner", 820)]
    assert _pending_files(tmp_db_dir) == []
    page = admin_client.get("/upload_excel").get_data(as_text=True)
    assert "with the 1 price(s) you entered" in page


@pytest.mark.parametrize(
    ("value", "message"),
    [("", "Enter a price"), ("abc", "Enter a price"), ("-3", "positive number")],
)
def test_fix_rejects_bad_prices(admin_client, tmp_db_dir, value, message):
    _upload(admin_client, _blank_price_xlsx())
    response = admin_client.post("/upload_excel/fix", data={"price_0": value})
    assert response.status_code == 400
    assert message in response.get_data(as_text=True)
    assert _expense_items() == []
    assert len(_pending_files(tmp_db_dir)) == 1


def test_fix_without_pending_upload_says_expired(admin_client):
    response = admin_client.post("/upload_excel/fix", data={"price_0": "1"})
    assert response.status_code == 302
    page = admin_client.get("/upload_excel").get_data(as_text=True)
    assert "That upload has expired" in page


def test_fix_ignores_a_forged_token(admin_client, tmp_db_dir):
    with admin_client.session_transaction() as sess:
        sess["pending_import"] = "../../etc/passwd"
    response = admin_client.post("/upload_excel/fix", data={"price_0": "1"})
    assert response.status_code == 302
    assert _expense_items() == []


def test_cancel_discards_the_pending_upload(admin_client, tmp_db_dir):
    _upload(admin_client, _blank_price_xlsx())
    response = admin_client.post("/upload_excel/cancel")
    assert response.status_code == 302
    assert _pending_files(tmp_db_dir) == []
    assert _expense_items() == []


@pytest.mark.parametrize("path", ["/upload_excel/fix", "/upload_excel/cancel"])
def test_fix_and_cancel_require_admin(logged_in_client, path):
    response = logged_in_client.post(path)
    assert response.status_code == 302
    assert "/admin/login" in response.location
