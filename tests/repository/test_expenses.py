"""Unit tests for repository.expenses against real per-year SQLite files."""

import sqlite3
from contextlib import closing

import pytest

from repository import ConversionFailed, InvalidEdit, RecordNotFound
from repository import expenses as repo
from setup.setup_db import db_exists


def _add(date="2025-05-01", price=10.0, currency="SGD", price_sgd=None, **kw):
    return repo.add_expense(
        date=date,
        category=kw.get("category", "Food"),
        item=kw.get("item", "Lunch"),
        location=kw.get("location", "Cafe"),
        price=price,
        currency=currency,
        price_sgd=price if price_sgd is None else price_sgd,
    )


def _raw(tmp_db_dir, year, expense_id):
    with closing(sqlite3.connect(str(tmp_db_dir / f"expenses_{year}.db"))) as conn:
        return conn.execute(
            "SELECT date, item, price, currency, price_sgd FROM expenses WHERE id = ?",
            (expense_id,),
        ).fetchone()


def test_add_expense_routes_by_date_and_stores_cents(tmp_db_dir):
    """The row lands in its date's year file; money is stored as cents."""
    result = _add(date="2024-02-29", price="12.345", currency="USD", price_sgd=16.6)
    assert (result.year, result.moved) == (2024, False)
    assert _raw(tmp_db_dir, 2024, result.id) == (
        "2024-02-29",
        "Lunch",
        1235,
        "USD",
        1660,
    )
    assert not db_exists(2025)


def test_add_expense_rejects_out_of_range_year(tmp_db_dir):
    """A date outside the accepted years never names (or creates) a file."""
    with pytest.raises(ValueError):
        _add(date="1999-01-01")
    assert list(tmp_db_dir.iterdir()) == []


def test_filtered_expenses_returns_dollars_and_filters(tmp_db_dir):
    """Rows come back in dollars, newest first, with month/category/q filters."""
    _add(date="2025-05-01", price=10.5, item="Lunch")
    _add(date="2025-05-03", price=2, item="Coffee 100%", category="Drinks")
    _add(date="2025-06-01", price=7, item="Dinner")

    rows, columns = repo.filtered_expenses(2025)
    assert columns[0] == "id"
    price = columns.index("price")
    assert [r[columns.index("date")] for r in rows] == [
        "2025-06-01",
        "2025-05-03",
        "2025-05-01",
    ]
    assert rows[-1][price] == 10.5

    rows, _ = repo.filtered_expenses(2025, month="5")
    assert len(rows) == 2
    rows, _ = repo.filtered_expenses(2025, category="Drinks")
    assert len(rows) == 1
    rows, _ = repo.filtered_expenses(2025, q="100%")
    assert len(rows) == 1
    rows, _ = repo.filtered_expenses(2025, q="%")  # wildcard is escaped
    assert len(rows) == 1


def test_reads_on_missing_year_are_empty_and_create_nothing(tmp_db_dir):
    """Every read helper treats a missing year file as empty."""
    assert repo.filtered_expenses(2020) == ([], repo.filtered_expenses(2020)[1])
    assert repo.categories(2020) == []
    assert repo.category_totals(2020, 1) == []
    assert repo.daily_totals(2020, 1) == []
    assert repo.monthly_totals(2020) == []
    assert repo.expenses_between(2020, "2020-01-01", "2020-12-31")[0] == []
    assert repo.month_summary(2020, 1) == repo.MonthSummary()
    assert list(tmp_db_dir.iterdir()) == []


def test_month_summary_aggregates_in_dollars(tmp_db_dir):
    """Totals, per-currency and per-category sums are exact dollars."""
    _add(date="2025-05-01", price=0.1, category="Food")
    _add(date="2025-05-02", price=0.2, category="Food")
    _add(date="2025-05-02", price=10, currency="USD", price_sgd=13.5, category="Fun")
    _add(date="2025-04-30", price=99)  # other month

    summary = repo.month_summary(2025, 5)
    assert summary.total_sgd == 13.8
    assert sorted(summary.by_currency) == [("SGD", 0.3, 0.3), ("USD", 10.0, 13.5)]
    assert summary.by_category == [("Fun", 13.5), ("Food", 0.3)]
    assert sorted(summary.by_category_currency) == [
        ("Food", "SGD", 0.3, 0.3),
        ("Fun", "USD", 10.0, 13.5),
    ]
    assert repo.category_totals(2025, 5) == summary.by_category


def test_daily_monthly_and_category_lists(tmp_db_dir):
    """Plot helpers group by day / month and return dollars."""
    _add(date="2025-05-01", price=1)
    _add(date="2025-05-01", price=2)
    _add(date="2025-05-09", price=3)
    _add(date="2025-07-01", price=4)
    assert repo.daily_totals(2025, "05") == [(1, 3.0), (9, 3.0)]
    assert repo.monthly_totals(2025) == [(5, 6.0), (7, 4.0)]
    assert repo.categories(2025) == ["Food"]
    rows, columns = repo.expenses_between(2025, "2025-05-01", "2025-05-31")
    assert len(rows) == 3
    assert "price_sgd" in columns


def test_range_daily_totals_spans_year_files(tmp_db_dir):
    """A range across years reads each year's file and sums per day."""
    _add(date="2024-12-31", price=1.1)
    _add(date="2025-01-01", price=2.2)
    _add(date="2025-01-01", price=3.3)
    _add(date="2025-03-01", price=9)  # outside the range
    assert repo.range_daily_totals("2024-12-30", "2025-01-02") == [
        ("2024-12-31", 1.1),
        ("2025-01-01", 5.5),
    ]
    assert not db_exists(2023)


def test_delete_expense(tmp_db_dir):
    """delete_expense reports whether a row was removed."""
    result = _add()
    assert repo.delete_expense(2025, result.id) is True
    assert repo.delete_expense(2025, result.id) is False
    assert repo.delete_expense(2019, 1) is False
    assert not db_exists(2019)


# --- the shared edit path ---------------------------------------------------


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({}, "Invalid column name."),
        ({"fields": {}}, "Nothing to edit."),
        ({"fields": "x"}, "Nothing to edit."),
        ({"column": "id", "value": 5}, "Invalid column name."),
        ({"fields": {"price_sgd": 1}}, "price_sgd is derived"),
    ],
)
def test_parse_edit_fields_rejects(data, message):
    """Only whitelisted columns can be edited; price_sgd and id never."""
    with pytest.raises(InvalidEdit, match=message):
        repo.parse_edit_fields(data)


def test_parse_edit_fields_accepts_both_forms():
    """Both the fields dict and the single column/value form are accepted."""
    assert repo.parse_edit_fields({"column": "item", "value": "x"}) == {"item": "x"}
    assert repo.parse_edit_fields({"fields": {"item": "x", "price": 2}}) == {
        "item": "x",
        "price": 2,
    }
    assert repo.EDITABLE_COLUMNS == {
        "date",
        "category",
        "item",
        "location",
        "price",
        "currency",
    }


def test_edit_expense_text_fields_strip_and_keep_price(tmp_db_dir):
    """Text edits are stripped; no reconversion when price/currency unchanged."""
    result = _add(price=10, currency="USD", price_sgd=13)

    def boom(*_):
        raise AssertionError("conversion must not run")

    out = repo.edit_expense(2025, result.id, {"item": "  Brunch  "}, convert=boom)
    assert out == repo.EditResult(id=result.id, year=2025, moved=False)
    assert _raw(tmp_db_dir, 2025, result.id) == (
        "2025-05-01",
        "Brunch",
        1000,
        "USD",
        1300,
    )


def test_edit_expense_price_change_reconverts(tmp_db_dir):
    """Changing the price re-runs conversion and updates price_sgd."""
    result = _add(price=10, currency="USD", price_sgd=13)
    calls = []

    def convert(amount, currency):
        calls.append((amount, currency))
        return amount * 2

    repo.edit_expense(2025, result.id, {"price": "12.50"}, convert=convert)
    assert calls == [(12.5, "USD")]
    assert _raw(tmp_db_dir, 2025, result.id)[2:] == (1250, "USD", 2500)


def test_edit_expense_conversion_failure(tmp_db_dir):
    """A failed conversion raises ConversionFailed and changes nothing."""
    result = _add()
    with pytest.raises(ConversionFailed, match="'EUR'"):
        repo.edit_expense(2025, result.id, {"currency": "EUR"}, convert=lambda *_: None)
    assert _raw(tmp_db_dir, 2025, result.id)[3] == "SGD"


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"date": "2025-13-01"}, "Invalid date"),
        ({"date": "1999-01-01"}, "Year must be between"),
        ({"currency": "XXX"}, "Unsupported currency code: XXX"),
        ({"price": "-1"}, "greater than zero"),
        ({"price": "abc"}, "greater than zero"),
    ],
)
def test_edit_expense_invalid_values(tmp_db_dir, fields, message):
    """Bad values raise InvalidEdit with a user-facing message."""
    result = _add()
    with pytest.raises(InvalidEdit, match=message):
        repo.edit_expense(2025, result.id, fields)


def test_edit_expense_not_found(tmp_db_dir):
    """Missing rows and missing year files raise RecordNotFound."""
    _add()
    with pytest.raises(RecordNotFound):
        repo.edit_expense(2025, 999, {"item": "x"})
    with pytest.raises(RecordNotFound):
        repo.edit_expense(2019, 1, {"item": "x"})
    assert not db_exists(2019)


def test_edit_expense_date_into_other_year_moves_row(tmp_db_dir):
    """A cross-year date edit moves the row to the target year's file."""
    result = _add(item="Trip")
    out = repo.edit_expense(2025, result.id, {"date": "2024-3-5"})
    assert out.moved and out.year == 2024
    assert _raw(tmp_db_dir, 2025, result.id) is None
    assert _raw(tmp_db_dir, 2024, out.id) == ("2024-03-05", "Trip", 1000, "SGD", 1000)
