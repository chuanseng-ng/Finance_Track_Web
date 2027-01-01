"""Tests for rows that span years: recurring, salary, budgets, system."""

import sqlite3
from contextlib import closing

import pytest

from repository import InvalidEdit, RecordNotFound, system
from repository import budgets as budget_repo
from repository import recurring as recurring_repo
from repository import salary as salary_repo
from repository.common import active_rows, year_of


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


def _db(tmp_db_dir):
    return closing(sqlite3.connect(str(tmp_db_dir / "finance.db")))


def test_year_of_validates():
    """year_of returns a date's (validated) year."""
    assert year_of("2025-06-01") == 2025
    with pytest.raises(ValueError):
        year_of("1999-01-01")
    with pytest.raises(ValueError):
        year_of("nonsense")


def test_active_rows_filters_on_range_across_years(tmp_db_dir):
    """Active = started by range end and open-ended or ending after range start."""
    assert active_rows("salary", ("amount",), "2025-01-01", "2025-01-31") == []
    _recurring(start="2024-06-01", end="", item="open")
    _recurring(start="2024-01-01", end="2024-12-31", item="ended")
    _recurring(start="2025-03-01", end="2025-12-31", item="current")
    _recurring(start="2025-09-01", end="", item="future")
    items = active_rows("recurring_expenses", ("item",), "2025-03-01", "2025-03-31")
    assert sorted(r[0] for r in items) == ["current", "open"]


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


def test_recurring_active_totals_are_per_month(tmp_db_dir):
    """Both stored amounts are monthly, with or without an end date."""
    _recurring(start="2025-01-01", end="2025-12-31", ori=100, cur="JPY", monthly=1)
    _recurring(start="2025-01-01", ori=5, monthly=5, category="Phone")
    totals = recurring_repo.active_totals("2025-05-01", "2025-05-31")
    assert sorted(totals.by_currency) == [("JPY", 100.0, 1.0), ("SGD", 5.0, 5.0)]
    assert totals.by_category[0] == ("Phone", 5.0)


def test_recurring_month_totals_covers_the_whole_month(tmp_db_dir):
    _recurring(start="2024-02-29", ori=5, monthly=5)
    assert recurring_repo.month_totals(2024, 2).total_sgd == 5.0
    assert recurring_repo.month_totals(2024, 1).total_sgd == 0.0


def test_list_recurring_not_ended_on(tmp_db_dir):
    """not_ended_on keeps open-ended rows and rows ending that day or later."""
    _recurring(start="2024-01-01", end="2025-05-31", item="ended")
    _recurring(start="2024-01-01", end="2025-06-01", item="ends_today")
    _recurring(start="2024-01-01", end="", item="open")
    items = sorted(r[4] for r in recurring_repo.list_recurring("2025-06-01"))
    assert items == ["ends_today", "open"]
    assert len(recurring_repo.list_recurring()) == 3
    assert recurring_repo.count_ended("2025-06-01") == 1


def test_recurring_crud(tmp_db_dir):
    """List (newest first, dollars), read start date, update and delete."""
    assert recurring_repo.list_recurring() == []
    assert recurring_repo.delete_recurring(2024, 1) is False
    with pytest.raises(RecordNotFound):
        recurring_repo.get_start_date(2024, 1)
    assert not (tmp_db_dir / "finance.db").exists()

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
    with _db(tmp_db_dir) as conn:
        assert conn.execute(
            "SELECT end_date, item, ori_price, price_sgd FROM recurring_expenses "
            "WHERE id = ?",
            (old_id,),
        ).fetchone() == ("2024-12-31", "older", 2000, 150)
    assert not recurring_repo.update_recurring(
        2024, 999, "", "a", "b", "c", 1, "SGD", 1
    )
    # Ids are scoped to the start date's year (the year the list shows).
    assert not recurring_repo.update_recurring(
        2025, old_id, "", "a", "b", "c", 1, "SGD", 1
    )
    with pytest.raises(RecordNotFound):
        recurring_repo.get_start_date(2025, old_id)
    assert recurring_repo.delete_recurring(2025, old_id) is False

    assert recurring_repo.delete_recurring(2024, old_id) is True
    assert recurring_repo.delete_recurring(2024, old_id) is False
    with pytest.raises(RecordNotFound):
        recurring_repo.get_start_date(2024, old_id)


def test_salary_add_closes_open_salary_from_earlier_years(tmp_db_dir):
    """A new salary closes the open-ended one, whatever year it started in."""
    salary_repo.add_salary("2024-01-01", 5000, 5000, "SGD")
    salary_repo.add_salary("2025-04-01", 6000.5, 4500, "USD")
    with _db(tmp_db_dir) as conn:
        assert conn.execute(
            "SELECT start_date, end_date, amount, ori_amount, currency FROM salary "
            "ORDER BY id"
        ).fetchall() == [
            ("2024-01-01", "2025-03-31", 500000, 500000, "SGD"),
            ("2025-04-01", "", 600050, 450000, "USD"),
        ]
    assert salary_repo.active_total("2025-03-01", "2025-03-31") == 5000.0
    assert salary_repo.active_total("2025-04-01", "2025-04-30") == 6000.5


def test_salary_is_prorated_when_it_changes_mid_month(tmp_db_dir):
    """A raise on 16 April blends 15 days of each salary, not their sum."""
    salary_repo.add_salary("2025-01-01", 5000, 5000, "SGD")
    salary_repo.add_salary("2025-04-16", 6000, 6000, "SGD")
    assert salary_repo.active_total("2025-04-01", "2025-04-30") == 5500.0
    assert salary_repo.active_total("2025-03-01", "2025-03-31") == 5000.0
    assert salary_repo.active_total("2025-05-01", "2025-05-31") == 6000.0


def test_salary_ending_before_it_starts_counts_nothing(tmp_db_dir):
    """Rows like this were left behind by backdated salaries before V5.13."""
    salary_repo.add_salary("2025-04-01", 1500, 1500, "SGD")
    with _db(tmp_db_dir) as conn:
        conn.execute(
            "INSERT INTO salary (start_date, end_date, amount) "
            "VALUES ('2025-04-20', '2025-04-10', 300000)"
        )
        conn.commit()
    assert salary_repo.active_total("2025-04-01", "2025-04-30") == 1500.0


def _periods():
    return [(s.start_date, s.end_date) for s in reversed(salary_repo.list_salaries())]


def test_backdated_salary_fits_between_its_neighbours(tmp_db_dir):
    for start in ("2025-01-01", "2025-07-01", "2025-04-01", "2024-06-01"):
        salary_repo.add_salary(start, 1000, 1000, "SGD")
    assert _periods() == [
        ("2024-06-01", "2024-12-31"),
        ("2025-01-01", "2025-03-31"),
        ("2025-04-01", "2025-06-30"),
        ("2025-07-01", ""),
    ]
    with pytest.raises(InvalidEdit):
        salary_repo.add_salary("2025-04-01", 2000, 2000, "SGD")


def test_deleting_a_salary_gives_its_dates_to_the_one_before(tmp_db_dir):
    assert salary_repo.delete_salary(1) is False  # no database yet
    for start in ("2025-01-01", "2025-04-01", "2025-07-01"):
        salary_repo.add_salary(start, 1000, 1000, "SGD")
    newest, middle, _ = (s.id for s in salary_repo.list_salaries())
    assert salary_repo.delete_salary(middle)
    assert _periods() == [("2025-01-01", "2025-06-30"), ("2025-07-01", "")]
    assert salary_repo.delete_salary(newest)
    assert _periods() == [("2025-01-01", "")]
    assert salary_repo.delete_salary(newest) is False


def test_budgets_carry_over_once_into_an_empty_year(tmp_db_dir):
    assert budget_repo.carry_over(2026) == 0  # no database yet
    budget_repo.upsert_budget(2025, "Food", 100)
    budget_repo.upsert_budget(2025, "Travel", 200)
    budget_repo.upsert_budget(2025, "Gone", 1)
    gone = next(b[0] for b in budget_repo.list_budgets(2025) if b[1] == "Gone")
    budget_repo.delete_budget(2025, gone)
    assert budget_repo.carry_over(2026) == 2
    carried = budget_repo.list_budgets(2026)
    assert [b[1:] for b in carried] == [("Food", 100.0), ("Travel", 200.0)]
    assert len(budget_repo.list_budgets(2025)) == 2
    # Removed for good later: they do not come back.
    with _db(tmp_db_dir) as conn:
        conn.execute("DELETE FROM budgets WHERE year = 2026")
        conn.commit()
    assert budget_repo.carry_over(2026) == 0
    assert budget_repo.list_budgets(2026) == []


def test_budgets_are_not_carried_into_a_year_that_has_some(tmp_db_dir):
    budget_repo.upsert_budget(2025, "Food", 100)
    budget_repo.upsert_budget(2026, "Travel", 50)
    assert budget_repo.carry_over(2026) == 0
    assert len(budget_repo.list_budgets(2026)) == 1


def test_first_salary_starting_mid_month_is_prorated(tmp_db_dir):
    salary_repo.add_salary("2025-04-21", 3000, 3000, "SGD")
    assert salary_repo.active_total("2025-04-01", "2025-04-30") == 1000.0


def test_budgets_crud_and_ordering(tmp_db_dir):
    """Upsert replaces by (year, category); listing is in dollars, per year."""
    assert budget_repo.delete_budget(2025, 1) is False  # no database yet
    budget_repo.upsert_budget(2025, "Travel", 100)
    budget_repo.upsert_budget(2025, "Food", "250.75")
    budget_repo.upsert_budget(2025, "Travel", 150)
    budget_repo.upsert_budget(2024, "Travel", 80)
    assert [b[1:] for b in budget_repo.list_budgets(2025)] == [
        ("Food", 250.75),
        ("Travel", 150.0),
    ]
    assert [b[1:] for b in budget_repo.list_budgets(2024)] == [("Travel", 80.0)]
    assert [b[1] for b in budget_repo.list_budgets(2025, ordered=False)] == [
        "Travel",
        "Food",
    ]
    food_id = budget_repo.list_budgets(2025)[0][0]
    assert budget_repo.delete_budget(2024, food_id) is False  # other year
    assert budget_repo.delete_budget(2025, food_id) is True
    assert budget_repo.delete_budget(2025, food_id) is False
    assert budget_repo.list_budgets(2019) == []


def test_budget_alert_log_dedupes_and_forgets(tmp_db_dir):
    """record_alerts returns only new categories; forget_alerts allows a retry."""
    first = budget_repo.record_alerts("2025-05", 90, "t", ["Food", "Fun"])
    assert first == ["Food", "Fun"]
    assert budget_repo.record_alerts("2025-05", 90, "t", ["Food"]) == []
    assert budget_repo.record_alerts("2025-06", 90, "t", ["Food"]) == ["Food"]
    budget_repo.forget_alerts("2025-05", ["Food"])
    assert budget_repo.record_alerts("2025-05", 90, "t", ["Food", "Fun"]) == ["Food"]


def test_ping_creates_and_probes_database(tmp_db_dir):
    """ping() opens (creating if needed) the DB and runs a query."""
    system.ping()
    assert (tmp_db_dir / "finance.db").is_file()
