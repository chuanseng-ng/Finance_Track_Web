"""UX quick wins: dashboard figures, text rules, currency drop-down, navbar,
notices and the category legend."""

from datetime import date
from pathlib import Path
from unittest.mock import patch

from repository.common import MAX_TEXT_LENGTH
from setup.setup_stg import COMMON_CURRENCIES
from tests.routes.conftest import seed_budget, seed_expense, seed_recurring

_TODAY = date.today()
_THIS_MONTH = f"{_TODAY.year}-{_TODAY.month:02d}"


def test_budget_shows_real_percentage(logged_in_client):
    """Over budget, the label says 103.7% (not a capped 100%), and the bar's
    width input keeps the real value (dashboard.js clamps the width)."""
    seed_budget(logged_in_client, category="Food", monthly_amount=150, year=_TODAY.year)
    seed_expense(
        logged_in_client, category="Food", date=f"{_THIS_MONTH}-01", price=155.57
    )
    html = logged_in_client.get("/").get_data(as_text=True)
    assert "SGD 155.57 of 150.00 (103.7%)" in html
    assert 'data-pct="103.7"' in html
    assert 'aria-valuenow="100"' in html
    assert "(100%)" not in html


def test_budget_figures_always_two_decimals(logged_in_client):
    seed_budget(logged_in_client, category="Food", monthly_amount=200, year=_TODAY.year)
    seed_expense(logged_in_client, category="Food", date=f"{_THIS_MONTH}-01", price=50)
    html = logged_in_client.get("/").get_data(as_text=True)
    assert "SGD 50.00 of 200.00 (25.0%)" in html


def test_item_and_location_accept_any_characters(logged_in_client):
    resp = seed_expense(
        logged_in_client,
        item="7-Eleven coffee (2x) & café",
        location="Block 123, #01-45",
    )
    assert resp.status_code == 200, resp.get_json()


def test_item_too_long_is_rejected(logged_in_client):
    resp = seed_expense(logged_in_client, item="x" * (MAX_TEXT_LENGTH + 1))
    assert resp.status_code == 400
    assert "Item must be at most" in resp.get_json()["error"]


def test_location_too_long_is_rejected_for_recurring(logged_in_client):
    resp = seed_recurring(logged_in_client, location="y" * (MAX_TEXT_LENGTH + 1))
    assert resp.status_code == 400
    assert "Location must be at most" in resp.get_json()["error"]


def test_edit_rejects_long_item_but_keeps_an_unchanged_one(logged_in_client):
    seed_expense(logged_in_client, date="2025-05-01")
    resp = logged_in_client.post(
        "/expense/1/edit",
        json={"year": 2025, "fields": {"item": "z" * (MAX_TEXT_LENGTH + 1)}},
    )
    assert resp.status_code == 400
    resp = logged_in_client.post(
        "/expense/1/edit", json={"year": 2025, "fields": {"item": "Lunch", "price": 12}}
    )
    assert resp.status_code == 200


def test_dashboard_forms(logged_in_client):
    """No letters-only pattern, a length limit, a decimal keypad for Cost and
    currency drop-downs that remember the last choice."""
    html = logged_in_client.get("/").get_data(as_text=True)
    assert "pattern=" not in html
    assert 'id="item" class="form-control"' in html
    assert f'maxlength="{MAX_TEXT_LENGTH}"' in html
    assert 'inputmode="decimal"' in html
    assert (
        '<select id="currency" class="form-select" required data-ft-remember-currency>'
        in html
    )
    for code in COMMON_CURRENCIES:
        assert f'<option value="{code}"' in html
    assert '<option value="SGD" selected>' in html
    assert "data-ft-remember-category" in html
    assert 'id="ft-dashboard-live"' in html


def test_edit_dialog_currency_is_a_drop_down(logged_in_client):
    for page in ("/expenses", "/recurring"):
        html = logged_in_client.get(page).get_data(as_text=True)
        assert '<select id="edit-currency" class="form-select" required>' in html


def test_empty_state_for_a_new_user(logged_in_client):
    html = logged_in_client.get("/").get_data(as_text=True)
    assert "Nothing spent this month yet" in html


def test_category_totals_beside_the_donut(logged_in_client):
    seed_expense(logged_in_client, category="Food", date=f"{_THIS_MONTH}-01", price=30)
    seed_expense(
        logged_in_client, category="Transport", date=f"{_THIS_MONTH}-02", price=12.5
    )
    html = logged_in_client.get("/").get_data(as_text=True)
    assert "Nothing spent this month yet" not in html
    food = html.index('<span class="ft-legend-name">Food</span>')
    transport = html.index('<span class="ft-legend-name">Transport</span>')
    assert food < transport  # biggest first
    assert "SGD 30.00" in html and "SGD 12.50" in html
    assert 'data-ft-color="#257de0"' in html  # the donut's first colour


def test_logout_in_navbar_when_logged_in(logged_in_client, client):
    html = logged_in_client.get("/expenses").get_data(as_text=True)
    assert 'id="nav-logout" href="/logout"' in html


def test_no_logout_in_navbar_when_logged_out(client):
    assert b'id="nav-logout"' not in client.get("/login").data


@patch("routes.admin_routes.get_admin_credentials", return_value=("admin", "hashed"))
@patch("routes.admin_routes.check_password_hash", return_value=True)
def test_no_login_successful_notice(mock_hash, mock_creds, client):
    """The admin login no longer leaves a 'Login successful!' notice that
    used to show up on some later page."""
    client.post("/admin/login", data={"username": "admin", "password": "pass"})
    for page in ("/admin/dashboard", "/budgets"):
        assert b"Login successful" not in client.get(page).data


def test_notice_shows_on_the_next_page(logged_in_client):
    """A notice shows on the page it redirects to, whichever page that is."""
    with logged_in_client.session_transaction() as sess:
        sess["_flashes"] = [("info", "Hello there")]
    html = logged_in_client.get("/expenses").get_data(as_text=True)
    assert "Hello there" in html
    assert b"Hello there" not in logged_in_client.get("/expenses").data


def test_notice_shows_once_on_pages_with_their_own_spot(client):
    with client.session_transaction() as sess:
        sess["_flashes"] = [("warning", "Only once")]
    html = client.get("/login").get_data(as_text=True)
    assert html.count("Only once") == 1


def test_unused_add_template_is_gone():
    assert not (Path(__file__).parents[2] / "src/templates/add.html").exists()


def test_expense_list_count_and_total_for_filter(logged_in_client):
    seed_expense(logged_in_client, date="2025-05-01", price=10.25, category="Food")
    seed_expense(logged_in_client, date="2025-05-02", price=4.75, category="Food")
    seed_expense(logged_in_client, date="2025-06-01", price=100, category="Travel")
    html = logged_in_client.get("/expenses?year=2025").get_data(as_text=True)
    assert "<strong>3 expenses</strong>" in html
    assert "<strong data-ft-num>SGD 115.00</strong> total" in html
    html = logged_in_client.get("/expenses?year=2025&category=Food").get_data(
        as_text=True
    )
    assert "<strong>2 expenses</strong>" in html
    assert "<strong data-ft-num>SGD 15.00</strong> total" in html


def test_expense_list_has_no_id_column_and_icon_buttons(logged_in_client):
    seed_expense(logged_in_client, date="2025-05-01")
    html = logged_in_client.get("/expenses?year=2025").get_data(as_text=True)
    assert "<th>ID</th>" not in html and ">ID</th>" not in html
    assert "ft-row-clickable" in html
    assert 'aria-label="Edit expense"' in html
    assert 'aria-label="Delete expense"' in html
