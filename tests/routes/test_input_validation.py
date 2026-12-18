"""Input validation on write routes (issue #143)."""

import pytest

from routes.recurring_routes import _compute_monthly_sgd
from tests.routes.conftest import seed_budget, seed_expense, seed_recurring, seed_salary


@pytest.mark.parametrize("price", ["abc", "NaN", "Infinity", "", None, -5, 0, "0"])
def test_add_expense_rejects_bad_price(logged_in_client, price):
    """Malformed, non-finite and non-positive prices are a 400, not a 500/200."""
    resp = seed_expense(logged_in_client, price=price)
    assert resp.status_code == 400
    assert "greater than zero" in resp.json["error"]


def test_add_expense_rejects_bad_date(logged_in_client):
    """A malformed date is a 400."""
    resp = seed_expense(logged_in_client, date="2025-02-30")
    assert resp.status_code == 400
    assert "YYYY-MM-DD" in resp.json["error"]


@pytest.mark.parametrize("price", ["abc", -1, 0])
def test_add_recurring_rejects_bad_price(logged_in_client, price):
    """Recurring prices must be positive numbers."""
    assert seed_recurring(logged_in_client, price=price).status_code == 400


@pytest.mark.parametrize("end_date", ["2024-12-31", "2024-11-15", "2025-02-28"])
def test_add_recurring_end_before_start(logged_in_client, end_date):
    """end_date before start_date is a 400 (previously ZeroDivisionError -> 500
    for one month before, and a negative amount for two months before)."""
    resp = seed_recurring(logged_in_client, start_date="2025-03-01", end_date=end_date)
    assert resp.status_code == 400
    assert "end_date" in resp.json["error"]


def test_add_recurring_bad_dates(logged_in_client):
    """Malformed start/end dates are a 400."""
    assert seed_recurring(logged_in_client, start_date="2025-1-x").status_code == 400
    assert seed_recurring(logged_in_client, end_date="nope").status_code == 400


def test_add_recurring_same_month_end_ok(logged_in_client):
    """An end_date later in the same month is valid (one-month span)."""
    resp = seed_recurring(
        logged_in_client, start_date="2025-03-10", end_date="2025-03-20"
    )
    assert resp.status_code == 200


def test_edit_recurring_end_before_start(logged_in_client):
    """Editing end_date to before the immutable start_date is a 400."""
    seed_recurring(logged_in_client, start_date="2025-03-01", end_date="2025-12-31")
    body = {
        "year": 2025,
        "category": "Subscription",
        "item": "Service",
        "location": "Online",
        "price": 10,
        "currency": "SGD",
        "end_date": "2025-02-01",
    }
    resp = logged_in_client.post("/recurring/1/edit", json=body)
    assert resp.status_code == 400
    body["end_date"] = "2025-13-01"
    assert logged_in_client.post("/recurring/1/edit", json=body).status_code == 400
    body["end_date"] = ""
    body["price"] = "-3"
    assert logged_in_client.post("/recurring/1/edit", json=body).status_code == 400


def test_compute_monthly_sgd_rejects_reversed_range():
    """The helper itself never divides by zero."""
    with pytest.raises(ValueError):
        _compute_monthly_sgd(120.0, "2025-03-01", "2025-02-01")
    assert _compute_monthly_sgd(120.0, "2025-01-01", "2025-12-31") == 10.0


@pytest.mark.parametrize("amount", ["abc", -100, 0])
def test_add_salary_rejects_bad_amount(logged_in_client, amount):
    """Salary amounts must be positive numbers."""
    assert seed_salary(logged_in_client, amount=amount).status_code == 400


def test_add_salary_rejects_bad_date(logged_in_client):
    """Malformed and out-of-range salary dates are a 400."""
    assert seed_salary(logged_in_client, start_date="2025-02-30").status_code == 400
    assert seed_salary(logged_in_client, start_date="1500-01-01").status_code == 400


@pytest.mark.parametrize("amount", ["abc", -1, 0, "NaN"])
def test_upsert_budget_rejects_bad_amount(logged_in_client, amount):
    """Budget amounts must be positive numbers."""
    assert seed_budget(logged_in_client, monthly_amount=amount).status_code == 400
