"""Salary rows: one open-ended salary at a time."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import date

from repository.common import Money, active_rows, year_of
from setup import clock
from setup.money import from_cents, to_cents
from setup.setup_db import database_exists, get_db, read_db


@dataclass(frozen=True)
class Salary:
    """One salary period, money in dollars. ``end_date`` is '' while open."""

    id: int
    start_date: str
    end_date: str
    amount_sgd: float
    ori_amount: float | None
    currency: str | None
    employer: str
    is_current: bool


def add_salary(
    start_date: str,
    close_date: str,
    amount_sgd: Money,
    ori_amount: Money,
    currency: str,
    employer: str = "",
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
            "INSERT INTO salary "
            "(start_date, end_date, amount, ori_amount, currency, employer) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (start_date, "", amount_cents, ori_cents, currency, employer.strip()),
        )
        conn.commit()


def active_total(range_start: str, range_end: str) -> float:
    """Return the SGD salary for the (one-month) date range, in dollars.

    Each salary counts for the share of the range's days it is in force, so a
    raise on the 15th blends both salaries instead of adding them up.
    """
    first, last = date.fromisoformat(range_start), date.fromisoformat(range_end)
    weighted = 0
    for amount, start, end in active_rows(
        "salary", ("amount", "start_date", "end_date"), range_start, range_end
    ):
        begins = max(first, date.fromisoformat(start[:10]))
        ends = min(last, date.fromisoformat(end[:10])) if end else last
        # A salary added with an earlier date could leave a row that ends before
        # it starts: that row counts for no days, not for negative ones.
        weighted += (amount or 0) * max(0, (ends - begins).days + 1)
    return from_cents(round(weighted / ((last - first).days + 1)))


def list_salaries(today: str | None = None) -> list[Salary]:
    """Every salary period, newest first; ``is_current`` marks the one paid
    on *today* (default: the real today, ISO date)."""
    today = today or clock.today().isoformat()
    with read_db() as conn:
        rows = conn.execute(
            "SELECT id, start_date, end_date, amount, ori_amount, currency, "
            "employer FROM salary ORDER BY start_date DESC, id DESC"
        ).fetchall()
    return [
        Salary(
            id=row[0],
            start_date=row[1] or "",
            end_date=row[2] or "",
            amount_sgd=from_cents(row[3] or 0),
            ori_amount=None if row[4] is None else from_cents(row[4]),
            currency=row[5],
            employer=row[6] or "",
            is_current=(row[1] or "") <= today and (not row[2] or row[2] >= today),
        )
        for row in rows
    ]


def update_salary(
    salary_id: int,
    *,
    amount_sgd: Money,
    ori_amount: Money,
    currency: str,
    employer: str,
) -> bool:
    """Change a salary's amount, currency and employer (its dates stay, since
    they chain to the salaries before and after it). False if no such row."""
    if not database_exists():
        return False
    with closing(get_db()) as conn:
        cursor = conn.execute(
            "UPDATE salary SET amount = ?, ori_amount = ?, currency = ?, "
            "employer = ? WHERE id = ?",
            (
                to_cents(amount_sgd),
                to_cents(ori_amount),
                currency,
                employer.strip(),
                salary_id,
            ),
        )
        conn.commit()
        return cursor.rowcount > 0
