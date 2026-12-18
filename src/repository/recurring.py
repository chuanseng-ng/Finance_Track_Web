"""Recurring expenses: stored in the year file of their start_date.

``ori_price`` is the raw total entered (original currency) and ``price_sgd``
the monthly-amortized SGD amount; both are dollars at this module's boundary.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field
from typing import Any

from repository.common import Money, active_rows, year_of
from repository.errors import RecordNotFound
from setup.money import from_cents, rows_money_to_dollars, to_cents
from setup.setup_db import db_exists, get_db, list_known_years, query_multi_year

LIST_COLUMNS = (
    "id",
    "start_date",
    "end_date",
    "category",
    "item",
    "location",
    "ori_price",
    "currency",
    "price_sgd",
)


@dataclass
class ActiveTotals:
    """Recurring spend active in a date range (dollars)."""

    total_sgd: float = 0.0
    # (currency, original-currency total, SGD total), in first-seen order.
    by_currency: list[tuple[str, float, float]] = field(default_factory=list)


def add_recurring(
    start_date: str,
    end_date: str,
    category: str,
    item: str,
    location: str,
    ori_price: Money,
    currency: str,
    monthly_sgd: Money,
) -> None:
    """Insert a recurring expense into the year file of ``start_date``."""
    year = year_of(start_date)
    values = (
        start_date,
        end_date,
        category,
        item,
        location,
        to_cents(ori_price),
        currency,
        to_cents(monthly_sgd),
    )
    with closing(get_db(year)) as conn:
        conn.execute(
            "INSERT INTO recurring_expenses (start_date, end_date, category, "
            "item, location, ori_price, currency, price_sgd) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            values,
        )
        conn.commit()


def list_recurring() -> list[list[Any]]:
    """Return every recurring row across all year files, newest start first.

    Columns are :data:`LIST_COLUMNS`; money is in dollars.
    """
    select = ", ".join(LIST_COLUMNS)
    raw = query_multi_year(
        list_known_years(),
        lambda _year, schema: (f"SELECT {select} FROM {schema}.recurring_expenses", ()),
    )
    raw.sort(key=lambda r: r[1] or "", reverse=True)
    return rows_money_to_dollars(raw, LIST_COLUMNS)


def get_start_date(year: int, rec_id: int) -> str:
    """Return the row's start_date; raise RecordNotFound if it does not exist."""
    if not db_exists(year):
        raise RecordNotFound(rec_id)
    with closing(get_db(year)) as conn:
        row = conn.execute(
            "SELECT start_date FROM recurring_expenses WHERE id = ?", (rec_id,)
        ).fetchone()
    if row is None:
        raise RecordNotFound(rec_id)
    return str(row[0])


def update_recurring(
    year: int,
    rec_id: int,
    end_date: str,
    category: str,
    item: str,
    location: str,
    ori_price: Money,
    currency: str,
    monthly_sgd: Money,
) -> bool:
    """Update every field but start_date; return False if the row is gone."""
    values = (
        end_date,
        category,
        item,
        location,
        to_cents(ori_price),
        currency,
        to_cents(monthly_sgd),
        rec_id,
    )
    with closing(get_db(year)) as conn:
        cursor = conn.execute(
            "UPDATE recurring_expenses SET end_date = ?, category = ?, item = ?, "
            "location = ?, ori_price = ?, currency = ?, price_sgd = ? WHERE id = ?",
            values,
        )
        conn.commit()
        return cursor.rowcount > 0


def delete_recurring(year: int, rec_id: int) -> bool:
    """Delete a recurring row; return False if it (or the year file) is missing."""
    if not db_exists(year):
        return False
    with closing(get_db(year)) as conn:
        cursor = conn.execute("DELETE FROM recurring_expenses WHERE id = ?", (rec_id,))
        if cursor.rowcount == 0:
            return False
        conn.commit()
    return True


def active_totals(range_start: str, range_end: str) -> ActiveTotals:
    """Sum recurring spend active in the range across all year files.

    Sums are taken in integer cents and converted to dollars once.
    """
    rows = active_rows(
        "recurring_expenses",
        ("currency", "ori_price", "price_sgd"),
        range_start,
        range_end,
    )
    by_currency: dict[str, list[int]] = {}
    for currency, ori, sgd in rows:
        acc = by_currency.setdefault(currency, [0, 0])
        acc[0] += ori or 0
        acc[1] += sgd or 0
    return ActiveTotals(
        total_sgd=from_cents(sum(r[2] or 0 for r in rows)),
        by_currency=[
            (cur, from_cents(ori), from_cents(sgd))
            for cur, (ori, sgd) in by_currency.items()
        ],
    )
