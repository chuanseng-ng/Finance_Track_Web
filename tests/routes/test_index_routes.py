"""Integration tests for index routes against a real SQLite DB."""

from datetime import date
from unittest.mock import patch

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


def test_upload_excel_get(logged_in_client):
    """GET /upload_excel renders the upload form."""
    response = logged_in_client.get("/upload_excel")
    assert response.status_code == 200
    assert b"Upload Excel File" in response.data


@patch("routes.index_routes.update_database_from_excel")
def test_upload_excel_post_success(mock_update, logged_in_client):
    """POST /upload_excel with valid data calls the import function."""
    mock_update.return_value = None
    response = logged_in_client.post(
        "/upload_excel",
        data={"excel_path": "mock.xlsx", "year": "2025"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    mock_update.assert_called_once_with("mock.xlsx", 2025)


def test_upload_excel_post_missing_data(logged_in_client):
    """POST /upload_excel with empty fields redirects back."""
    response = logged_in_client.post(
        "/upload_excel",
        data={"excel_path": "", "year": ""},
        follow_redirects=True,
    )
    assert response.status_code == 200


def test_upload_excel_post_invalid_year(logged_in_client):
    """POST /upload_excel with non-numeric year redirects back."""
    response = logged_in_client.post(
        "/upload_excel",
        data={"excel_path": "mock.xlsx", "year": "abc"},
        follow_redirects=True,
    )
    assert response.status_code == 200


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
