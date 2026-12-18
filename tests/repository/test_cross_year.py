"""Tests for the cross-year repositories: recurring, salary, budgets, system."""

import sqlite3
from contextlib import closing

import pytest

from repository import RecordNotFound, system
from repository import budgets as budget_repo
from repository import recurring as recurring_repo
from repository import salary as salary_repo
from repository.common import active_rows, year_of
from setup.setup_db import db_exists


def _recurring(start="2025-01-01", end="", ori=120, cur="SGD", monthly=10, **kw):
    recurring_repo.add_recurring(
        start_date=start,
        end_date=end,
        category=kw.get("category", "Bills"),
        item=kw.get("item", "Phone"),
        location="Online",
        ori_price=ori,
        currency=cur,
        monthly_sgd=monthly,
    )


def test_year_of_validates():
    """year_of routes a date to its (validated) year."""
    assert year_of("2025-06-01") == 2025
    with pytest.raises(ValueError):
        year_of("1999-01-01")
    with pytest.raises(ValueError):
        year_of("nonsense")


def test_active_rows_filters_on_range_across_years(tmp_db_dir):
    """Active = started by range end and open-ended or ending after range start."""
    _recurring(start="2024-06-01", end="", item="open")
    _recurring(start="2024-01-01", end="2024-12-31", item="ended")
    _recurring(start="2025-03-01", end="2025-12-31", item="current")
    _recurring(start="2025-09-01", end="", item="future")
    items = active_rows("recurring_expenses", ("item",), "2025-03-01", "2025-03-31")
    assert sorted(r[0] for r in items) == ["current", "open"]
    assert active_rows("salary", ("amount",), "2025-01-01", "2025-01-31", []) == []


def test_recurring_active_totals_sum_cents(tmp_db_dir):
    """Recurring totals are summed in cents then converted (no float drift)."""
    _recurring(start="2024-01-01", ori=0.1, monthly=0.1)
    _recurring(start="2025-01-01", ori=0.2, monthly=0.2)
    _recurring(start="2025-01-01", ori=10, cur="USD", monthly=13.5)
    totals = recurring_repo.active_totals("2025-05-01", "2025-05-31")
    assert totals.total_sgd == 13.8
    assert sorted(totals.by_currency) == [("SGD", 0.3, 0.3), ("USD", 10.0, 13.5)]
    assert recurring_repo.active_totals("2000-01-01", "2000-01-31") == (
        recurring_repo.ActiveTotals()
    )


def test_recurring_crud(tmp_db_dir):
    """List (newest first, dollars), read start date, update and delete."""
    _recurring(start="2024-02-01", item="old", ori=12.34)
    _recurring(start="2025-02-01", item="new")
    rows = recurring_repo.list_recurring()
    assert [r[4] for r in rows] == ["new", "old"]
    assert rows[1][6] == 12.34
    assert len(rows[0]) == len(recurring_repo.LIST_COLUMNS)

    old_id = rows[1][0]
    assert recurring_repo.get_start_date(2024, old_id) == "2024-02-01"
    assert recurring_repo.update_recurring(
        2024, old_id, "2024-12-31", "Bills", "older", "Shop", 20, "SGD", 1.5
    )
    with closing(sqlite3.connect(str(tmp_db_dir / "expenses_2024.db"))) as conn:
        assert conn.execute(
            "SELECT end_date, item, ori_price, price_sgd FROM recurring_expenses"
        ).fetchone() == ("2024-12-31", "older", 2000, 150)
    assert not recurring_repo.update_recurring(
        2024, 999, "", "a", "b", "c", 1, "SGD", 1
    )

    assert recurring_repo.delete_recurring(2024, old_id) is True
    assert recurring_repo.delete_recurring(2024, old_id) is False
    with pytest.raises(RecordNotFound):
        recurring_repo.get_start_date(2024, old_id)
    with pytest.raises(RecordNotFound):
        recurring_repo.get_start_date(2019, 1)
    assert recurring_repo.delete_recurring(2019, 1) is False
    assert not db_exists(2019)


def test_salary_add_closes_open_salary_in_other_years(tmp_db_dir):
    """A new salary closes the open-ended one, even in another year's file."""
    salary_repo.add_salary("2024-01-01", "2023-12-31", 5000, 5000, "SGD")
    salary_repo.add_salary("2025-04-01", "2025-03-31", 6000.5, 4500, "USD")
    with closing(sqlite3.connect(str(tmp_db_dir / "expenses_2024.db"))) as conn:
        assert conn.execute("SELECT end_date FROM salary").fetchone() == ("2025-03-31",)
    with closing(sqlite3.connect(str(tmp_db_dir / "expenses_2025.db"))) as conn:
        assert conn.execute(
            "SELECT end_date, amount, ori_amount, currency FROM salary"
        ).fetchone() == ("", 600050, 450000, "USD")
    assert salary_repo.active_total("2025-03-01", "2025-03-31") == 5000.0
    assert salary_repo.active_total("2025-04-01", "2025-04-30") == 6000.5


def test_budgets_crud_and_ordering(tmp_db_dir):
    """Upsert replaces by category; listing is in dollars, optionally ordered."""
    budget_repo.upsert_budget(2025, "Travel", 100)
    budget_repo.upsert_budget(2025, "Food", "250.75")
    budget_repo.upsert_budget(2025, "Travel", 150)
    assert [b[1:] for b in budget_repo.list_budgets(2025)] == [
        ("Food", 250.75),
        ("Travel", 150.0),
    ]
    assert [b[1] for b in budget_repo.list_budgets(2025, ordered=False)] == [
        "Travel",
        "Food",
    ]
    food_id = budget_repo.list_budgets(2025)[0][0]
    assert budget_repo.delete_budget(2025, food_id) is True
    assert budget_repo.delete_budget(2025, food_id) is False
    assert budget_repo.delete_budget(2019, 1) is False
    assert budget_repo.list_budgets(2019) == []
    assert not db_exists(2019)


def test_budget_alert_log_dedupes_and_forgets(tmp_db_dir):
    """record_alerts returns only new categories; forget_alerts allows a retry."""
    first = budget_repo.record_alerts(2025, "2025-05", 90, "t", ["Food", "Fun"])
    assert first == ["Food", "Fun"]
    assert budget_repo.record_alerts(2025, "2025-05", 90, "t", ["Food"]) == []
    assert budget_repo.record_alerts(2025, "2025-06", 90, "t", ["Food"]) == ["Food"]
    budget_repo.forget_alerts(2025, "2025-05", ["Food"])
    assert budget_repo.record_alerts(2025, "2025-05", 90, "t", ["Food", "Fun"]) == [
        "Food"
    ]


def test_ping_creates_and_probes_year_file(tmp_db_dir):
    """ping() opens (creating if needed) the year's DB and runs a query."""
    system.ping(2025)
    assert db_exists(2025)
