"""Route-level seed helpers and shared fixtures for integration tests."""

import pytest

from repository import InvalidEdit
from repository import categories as category_repo


@pytest.fixture(autouse=True)
def no_currency_conversion(monkeypatch):
    """Patch get_api_url to return None so routes skip HTTP currency conversion."""
    monkeypatch.setattr("setup.setup_stg.get_api_url", lambda: None)


def ensure_category(name):
    """Add ``name`` to the category list (only listed categories are accepted)."""
    try:
        category_repo.add(name)
    except InvalidEdit:  # already listed
        pass


def seed_expense(client, **kwargs):
    """List its category, POST a new expense and return the response."""
    data = {
        "date": kwargs.get("date", "2025-05-01"),
        "category": kwargs.get("category", "Food"),
        "item": kwargs.get("item", "Lunch"),
        "location": kwargs.get("location", "Cafe"),
        "price": kwargs.get("price", 10.0),
        "currency": kwargs.get("currency", "SGD"),
    }
    ensure_category(data["category"])
    return client.post("/add_expense", json=data)


def seed_budget(client, **kwargs):
    """List its category, POST a budget entry and return the response."""
    data = {
        "category": kwargs.get("category", "Food"),
        "monthly_amount": kwargs.get("monthly_amount", 500.0),
        "year": kwargs.get("year", 2025),
    }
    ensure_category(data["category"])
    return client.post("/budgets", json=data)


def seed_recurring(client, **kwargs):
    """List its category, POST a recurring expense and return the response."""
    data = {
        "start_date": kwargs.get("start_date", "2025-01-01"),
        "end_date": kwargs.get("end_date", "2025-12-31"),
        "category": kwargs.get("category", "Subscription"),
        "item": kwargs.get("item", "Service"),
        "location": kwargs.get("location", "Online"),
        "price": kwargs.get("price", 10.0),
        "currency": kwargs.get("currency", "SGD"),
    }
    ensure_category(data["category"])
    return client.post("/add_recurring", json=data)


def seed_salary(client, **kwargs):
    """POST a salary entry and return the response."""
    data = {
        "start_date": kwargs.get("start_date", "2025-01-01"),
        "amount": kwargs.get("amount", 5000.0),
        "currency": kwargs.get("currency", "SGD"),
    }
    if "employer" in kwargs:
        data["employer"] = kwargs["employer"]
    return client.post("/add_salary", json=data)
