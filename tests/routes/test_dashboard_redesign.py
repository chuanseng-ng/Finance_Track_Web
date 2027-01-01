"""Dashboard redesign: month switcher, recent expenses, one add form, the
fixed navbar and the Reports menu."""

from datetime import date
from unittest.mock import patch

from tests.routes.conftest import seed_budget, seed_expense, seed_salary

_TODAY = date.today()
_THIS = f"{_TODAY.year}-{_TODAY.month:02d}"


def _prev(year, month):
    return (year - 1, 12) if month == 1 else (year, month - 1)


def test_month_switcher_defaults_to_this_month(logged_in_client):
    html = logged_in_client.get("/").get_data(as_text=True)
    assert f">{_TODAY.strftime('%B %Y')}</h2>" in html
    py, pm = _prev(_TODAY.year, _TODAY.month)
    assert f'href="/?month={py}-{pm:02d}"' in html
    assert 'id="ft-month-next"' not in html  # nothing after this month
    assert "Back to this month" not in html


def test_month_switcher_shows_an_older_month(logged_in_client):
    seed_expense(logged_in_client, date="2025-03-10", price=12.5, item="March tea")
    seed_expense(logged_in_client, date=f"{_THIS}-01", price=99, item="Now coffee")
    html = logged_in_client.get("/?month=2025-03").get_data(as_text=True)
    assert ">March 2025</h2>" in html
    assert "March tea" in html and "Now coffee" not in html
    assert "SGD</span>12.50" in html
    assert 'href="/?month=2025-04"' in html and 'href="/?month=2025-02"' in html
    assert "Back to this month" in html


def test_bad_or_future_month_redirects(logged_in_client):
    for bad in ("2025-13", "nope", "1999-12", f"{_TODAY.year + 1}-01"):
        resp = logged_in_client.get(f"/?month={bad}")
        assert resp.status_code == 302, bad
        assert resp.location.endswith("/")


def test_old_month_sends_no_alert_email(logged_in_client):
    seed_budget(logged_in_client, category="Food", monthly_amount=10, year=2025)
    seed_expense(logged_in_client, date="2025-03-01", price=50, category="Food")
    with patch("routes.index_routes._send_budget_alert_emails") as send:
        logged_in_client.get("/?month=2025-03")
    send.assert_not_called()


def test_recent_expenses_card(logged_in_client):
    for i in range(10):
        seed_expense(logged_in_client, date=f"{_THIS}-01", item=f"Thing {i}", price=1)
    html = logged_in_client.get("/").get_data(as_text=True)
    assert html.count('class="ft-recent-row"') == 8
    assert "View all 10" in html
    assert f"/expenses?year={_TODAY.year}&amp;month={_TODAY.month:02d}" in html


def test_dashboard_has_one_add_form_and_no_plot_links(logged_in_client):
    html = logged_in_client.get("/").get_data(as_text=True)
    assert 'id="expense-form"' in html
    assert 'id="recurring-form"' not in html
    assert 'id="custom-range-form"' not in html
    assert "Upload Excel" not in html
    assert 'id="ft-fab"' in html


def test_recurring_page_has_the_add_form(logged_in_client):
    html = logged_in_client.get("/recurring").get_data(as_text=True)
    assert 'id="recurring-form"' in html


def test_fixed_navbar_on_every_page(logged_in_client):
    for page in (
        "/",
        "/expenses",
        "/recurring",
        "/income",
        "/budgets",
        "/deleted",
        "/plot_category_breakdown",
        "/plot_custom_expenditure",
    ):
        html = logged_in_client.get(page).get_data(as_text=True)
        for label in ("Dashboard", "Expenses", "Recurring", "Income", "Budgets"):
            assert f">{label}</a></li>" in html, (page, label)
        assert 'id="nav-reports"' in html and 'id="nav-more"' in html, page
        assert ">Recently deleted</a>" in html and ">Admin</a>" in html, page
        assert 'id="nav-logout"' in html, page
        assert html.count('aria-current="page"') <= 1, page


def test_active_nav_link(logged_in_client):
    html = logged_in_client.get("/budgets").get_data(as_text=True)
    assert 'class="nav-link active" aria-current="page" href="/budgets">Budgets' in html


def test_reports_menu_links(logged_in_client):
    html = logged_in_client.get("/").get_data(as_text=True)
    for url in (
        "/plot_expenditure",
        "/plot_category_breakdown",
        "/plot_custom_expenditure",
    ):
        assert f'href="{url}"' in html


def test_no_nav_links_when_logged_out(client):
    html = client.get("/login").get_data(as_text=True)
    assert 'id="nav-reports"' not in html


def test_statement_shows_salary_used(logged_in_client):
    """The dashboard's statement shows how much of the salary is spent."""
    seed_salary(logged_in_client, start_date="2025-01-01", amount=2000)
    seed_expense(logged_in_client, date=f"{_THIS}-01", price=1500)
    html = logged_in_client.get("/").get_data(as_text=True)
    assert "Left from salary" in html
    assert "75% of salary spent" in html
    assert "Salary SGD 2,000.00" in html
    assert 'class="metric-value is-accent"' in html


def test_statement_without_salary_has_no_meter(logged_in_client):
    seed_expense(logged_in_client, date=f"{_THIS}-01", price=1500)
    html = logged_in_client.get("/").get_data(as_text=True)
    assert "of salary spent" not in html
    assert 'class="metric-value is-negative"' in html
    assert "SGD</span>1,500.00" in html
