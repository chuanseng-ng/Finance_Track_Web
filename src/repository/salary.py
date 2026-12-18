"""Salary rows: one open-ended salary at a time, spanning year files."""

from __future__ import annotations

from contextlib import closing

from repository.common import Money, active_rows, year_of
from setup.money import from_cents, to_cents
from setup.setup_db import get_db, list_known_years


def add_salary(
    start_date: str,
    close_date: str,
    amount_sgd: Money,
    ori_amount: Money,
    currency: str,
) -> None:
    """Close any open-ended salary (in every year file) and insert a new one.

    Open-ended salaries get ``end_date = close_date``; the new row is stored in
    the year file of ``start_date`` with an open end (``''``).
    """
    year = year_of(start_date)
    amount_cents = to_cents(amount_sgd)
    ori_cents = to_cents(ori_amount)
    for known in list_known_years():
        with closing(get_db(known)) as conn:
            conn.execute(
                "UPDATE salary SET end_date = ? WHERE end_date = ''", (close_date,)
            )
            conn.commit()
    with closing(get_db(year)) as conn:
        conn.execute(
            "INSERT INTO salary (start_date, end_date, amount, ori_amount, currency) "
            "VALUES (?, ?, ?, ?, ?)",
            (start_date, "", amount_cents, ori_cents, currency),
        )
        conn.commit()


def active_total(range_start: str, range_end: str) -> float:
    """Return the SGD salary active in the date range, in dollars."""
    rows = active_rows("salary", ("amount",), range_start, range_end)
    return from_cents(sum(r[0] or 0 for r in rows))
