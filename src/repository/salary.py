"""Salary rows: one open-ended salary at a time."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta

from flask_babel import gettext

from repository.common import Money, active_rows, year_of
from repository.errors import InvalidEdit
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


def day_before(day: str) -> str:
    """The ISO date one day before ``day``."""
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def end_before_next(cur: sqlite3.Cursor, start: str, end: str = "") -> str:
    """``end``, or the day before the next salary after ``start`` if earlier."""
    following = cur.execute(
        "SELECT MIN(start_date) FROM salary WHERE start_date > ?", (start,)
    ).fetchone()[0]
    if not following:
        return end
    last = day_before(following)
    return min(end, last) if end else last


def add_salary(
    start_date: str,
    amount_sgd: Money,
    ori_amount: Money,
    currency: str,
    employer: str = "",
) -> None:
    """Insert a salary from ``start_date`` and fit it between its neighbours.

    The salary in force on that day now ends the day before. The new one runs
    until the day before the next salary starts, or has an open end (``''``)
    when it is the newest. Raises InvalidEdit if one already starts that day.
    """
    year_of(start_date)  # validates the date's year
    amount_cents = to_cents(amount_sgd)
    ori_cents = to_cents(ori_amount)
    with closing(get_db()) as conn:
        cur = conn.cursor()
        if cur.execute(
            "SELECT 1 FROM salary WHERE start_date = ?", (start_date,)
        ).fetchone():
            raise InvalidEdit(
                gettext("A salary already starts on that date. Edit it instead.")
            )
        cur.execute(
            "UPDATE salary SET end_date = ? "
            "WHERE start_date < ? AND (end_date = '' OR end_date >= ?)",
            (day_before(start_date), start_date, start_date),
        )
        cur.execute(
            "INSERT INTO salary "
            "(start_date, end_date, amount, ori_amount, currency, employer) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                start_date,
                end_before_next(cur, start_date),
                amount_cents,
                ori_cents,
                currency,
                employer.strip(),
            ),
        )
        conn.commit()


def active_total(range_start: str, range_end: str) -> float:
    """Return the home-currency salary for the (one-month) date range, in dollars.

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


def delete_salary(salary_id: int) -> bool:
    """Permanently delete a salary. False if no such row.

    The salary that ended the day before it began takes over its period, so
    removing a mistaken entry puts the earlier salary back in force.
    """
    if not database_exists():
        return False
    with closing(get_db()) as conn:
        row = conn.execute(
            "SELECT start_date, end_date FROM salary WHERE id = ?", (salary_id,)
        ).fetchone()
        if row is None:
            return False
        conn.execute("DELETE FROM salary WHERE id = ?", (salary_id,))
        conn.execute(
            "UPDATE salary SET end_date = ? WHERE end_date = ?",
            (row[1], day_before(row[0])),
        )
        conn.commit()
    return True
