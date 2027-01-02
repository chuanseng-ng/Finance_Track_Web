"""The home currency: chosen once, before any amount is saved, then locked."""

from unittest.mock import Mock, patch

import pytest

from setup import notify, setup_stg
from setup.home_currency import home_currency
from tests.routes.conftest import (
    seed_budget,
    seed_expense,
    seed_recurring,
    seed_salary,
)


def choose(client, code):
    return client.post(
        "/admin/home_currency", data={"currency": code}, follow_redirects=True
    ).get_data(as_text=True)


def test_default_is_sgd_and_dashboard_says_it_can_change(admin_client):
    assert home_currency() == "SGD"
    assert 'id="home-currency-hint"' in admin_client.get("/").get_data(as_text=True)


@pytest.mark.parametrize("seed", [seed_expense, seed_recurring, seed_salary])
def test_locked_once_an_amount_is_saved(admin_client, seed):
    assert "now USD" in choose(admin_client, "usd")
    assert seed(admin_client, currency="USD").status_code in (200, 302)
    assert "locked" in choose(admin_client, "EUR")
    assert home_currency() == "USD"
    assert "home-currency-hint" not in admin_client.get("/").get_data(as_text=True)


def test_deleted_budget_still_locks(admin_client):
    seed_budget(admin_client)
    deleted = admin_client.post("/budgets/1/delete", json={"year": 2025})
    assert deleted.status_code == 200
    choose(admin_client, "EUR")
    assert home_currency() == "SGD"


def test_only_an_admin_and_a_known_code(logged_in_client):
    choose(logged_in_client, "USD")
    assert home_currency() == "SGD"
    with logged_in_client.session_transaction() as sess:
        sess["admin_logged_in"] = True
    assert "from the list" in choose(logged_in_client, "ABC")
    assert home_currency() == "SGD"


def test_every_page_uses_the_chosen_currency(admin_client):
    """SGD appears only as a drop-down option once the home currency is USD."""
    choose(admin_client, "USD")
    seed_expense(admin_client, currency="USD")
    seed_recurring(admin_client, currency="USD")
    seed_salary(admin_client, currency="USD")
    seed_budget(admin_client)
    for path in (
        "/?month=2025-05",
        "/expenses?year=2025",
        "/recurring?show=all",
        "/income",
        "/budgets?year=2025",
        "/plot_category_breakdown?year=2025&month=5",
        "/plot_custom_expenditure?start_date=2025-05-01&end_date=2025-05-31",
        "/admin/dashboard",
        "/upload_excel",
    ):
        page = admin_client.get(path, follow_redirects=True).get_data(as_text=True)
        page = page.replace('<option value="SGD">SGD</option>', "")
        assert "SGD" not in page, path
        assert "USD" in page, path
    csv = admin_client.get("/export?year=2025").get_data(as_text=True)
    assert "price_usd" in csv.splitlines()[0]


def test_conversion_and_alert_email_use_it(admin_client):
    choose(admin_client, "EUR")
    setup_stg.clear_rate_cache()
    reply = Mock(status_code=200)
    reply.json.return_value = {"conversion_rates": {"SGD": 1.5, "EUR": 2.0}}
    with patch("setup.setup_stg.requests.get", return_value=reply):
        assert setup_stg.convert_to_sgd("http://x/", 10, "USD") == 20.0
    setup_stg.clear_rate_cache()
    line = notify._format_alert_line(
        {"category": "Food", "spent": 9, "budget": 10, "pct": 90}
    )
    assert "EUR" in line
