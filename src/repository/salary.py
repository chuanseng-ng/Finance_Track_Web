"""Salary rows: one open-ended salary at a time."""

from __future__ import annotations

from contextlib import closing

from repository.common import Money, active_rows, year_of
from setup.money import from_cents, to_cents
from setup.setup_db import get_db


def add_salary(
    start_date: str,
    close_date: str,
    amount_sgd: Money,
    ori_amount: Money,
    currency: str,
) -> None:
    """Close any open-ended salary and insert a new open-ended one (atomically).

    Open-ended salaries get ``end_date = close_date``; the new row has an open
    end (``''``).
    """
    year_of(start_date)  # validates the date's year
    amount_cents = to_cents(amount_sgd)
    ori_cents = to_cents(ori_amount)
    with closing(get_db()) as conn:
        conn.execute(
            "UPDATE salary SET end_date = ? WHERE end_date = ''", (close_date,)
        )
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
