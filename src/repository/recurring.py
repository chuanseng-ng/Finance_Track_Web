"""Recurring expenses. A row's year (for edit/delete URLs) is its start_date's.

``ori_price`` is the raw total entered (original currency) and ``price_sgd``
the monthly-amortized SGD amount; both are dollars at this module's boundary.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field
from typing import Any

from repository.common import (
    LIVE,
    Money,
    active_rows,
    deleted_stamp,
    live_where,
    year_of,
)
from repository.errors import RecordNotFound
from setup.money import from_cents, rows_money_to_dollars, to_cents
from setup.setup_db import database_exists, get_db, read_db

# Id lookups are scoped to the year the client shows the row under: the
# start date's year (the list renders ``start_date[:4]``).
_IN_YEAR = "substr(start_date, 1, 4) = ?"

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
    # (currency, original-currency amount per month, SGD per month), in
    # first-seen order. ``ori_price`` is a whole-span total, so it is spread
    # over the row's months the same way ``price_sgd`` was.
    by_currency: list[tuple[str, float, float]] = field(default_factory=list)
    # (category, SGD per month), largest first.
    by_category: list[tuple[str, float]] = field(default_factory=list)


def span_months(start_date: str, end_date: str | None) -> int:
    """Inclusive month count of a recurring row; 1 when open-ended.

    The divisor ``price_sgd`` was amortized with (see ``recurring_routes``).
    """
    if not end_date:
        return 1
    start_year, start_month = int(start_date[:4]), int(start_date[5:7])
    end_year, end_month = int(end_date[:4]), int(end_date[5:7])
    return max(1, (end_year - start_year) * 12 + (end_month - start_month) + 1)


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
    """Insert a recurring expense."""
    year_of(start_date)  # validates the start date's year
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
    with closing(get_db()) as conn:
        conn.execute(
            "INSERT INTO recurring_expenses (start_date, end_date, category, "
            "item, location, ori_price, currency, price_sgd) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            values,
        )
        conn.commit()


# A row has not ended on a day when it is open-ended (end_date '' or NULL)
# or its end_date is that day or later.
_NOT_ENDED = "(end_date IS NULL OR end_date = '' OR end_date >= ?)"


def list_recurring(not_ended_on: str | None = None) -> list[list[Any]]:
    """Return live recurring rows, newest start first.

    With *not_ended_on* (``YYYY-MM-DD``), only rows that have not ended by
    that day (open-ended, or end_date on or after it); otherwise every row.
    Columns are :data:`LIST_COLUMNS`; money is in dollars.
    """
    select = ", ".join(LIST_COLUMNS)
    where, params = (
        (live_where(_NOT_ENDED), (not_ended_on,)) if not_ended_on else (LIVE, ())
    )
    with read_db() as conn:
        raw = conn.execute(
            f"SELECT {select} FROM recurring_expenses WHERE {where} "
            "ORDER BY COALESCE(start_date, '') DESC, id",
            params,
        ).fetchall()
    return rows_money_to_dollars(raw, LIST_COLUMNS)


def count_ended(on: str) -> int:
    """Number of live recurring rows whose end_date is before *on*."""
    with read_db() as conn:
        return int(
            conn.execute(
                "SELECT COUNT(*) FROM recurring_expenses "
                f"WHERE {live_where(f'NOT {_NOT_ENDED}')}",
                (on,),
            ).fetchone()[0]
        )


def get_start_date(year: int, rec_id: int) -> str:
    """Return the row's start_date; raise RecordNotFound if it does not exist.

    ``year`` must be the start date's year (as the recurring list sends it).
    """
    if not database_exists():
        raise RecordNotFound(rec_id)
    with closing(get_db()) as conn:
        row = conn.execute(
            "SELECT start_date FROM recurring_expenses "
            f"WHERE id = ? AND {live_where(_IN_YEAR)}",
            (rec_id, str(year)),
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
        str(year),
    )
    with closing(get_db()) as conn:
        cursor = conn.execute(
            "UPDATE recurring_expenses SET end_date = ?, category = ?, item = ?, "
            "location = ?, ori_price = ?, currency = ?, price_sgd = ? "
            f"WHERE id = ? AND {live_where(_IN_YEAR)}",
            values,
        )
        conn.commit()
        return cursor.rowcount > 0


def delete_recurring(year: int, rec_id: int) -> bool:
    """Soft-delete a recurring row (set ``deleted_at``).

    Returns False if there is no such live row in ``year``.
    """
    if not database_exists():
        return False
    with closing(get_db()) as conn:
        cursor = conn.execute(
            "UPDATE recurring_expenses SET deleted_at = ? "
            f"WHERE id = ? AND {live_where(_IN_YEAR)}",
            (deleted_stamp(), rec_id, str(year)),
        )
        if cursor.rowcount == 0:
            return False
        conn.commit()
    return True


def active_totals(range_start: str, range_end: str) -> ActiveTotals:
    """Sum recurring spend active in the range.

    Sums are taken in integer cents and converted to dollars once.
    """
    rows = active_rows(
        "recurring_expenses",
        ("category", "currency", "ori_price", "price_sgd", "start_date", "end_date"),
        range_start,
        range_end,
    )
    by_currency: dict[str, list[int]] = {}
    by_category: dict[str, int] = {}
    for category, currency, ori, sgd, start, end in rows:
        acc = by_currency.setdefault(currency, [0, 0])
        acc[0] += round((ori or 0) / span_months(start, end))
        acc[1] += sgd or 0
        by_category[category] = by_category.get(category, 0) + (sgd or 0)
    return ActiveTotals(
        total_sgd=from_cents(sum(r[3] or 0 for r in rows)),
        by_currency=[
            (cur, from_cents(ori), from_cents(sgd))
            for cur, (ori, sgd) in by_currency.items()
        ],
        by_category=[
            (cat, from_cents(sgd))
            for cat, sgd in sorted(by_category.items(), key=lambda kv: -kv[1])
        ],
    )
