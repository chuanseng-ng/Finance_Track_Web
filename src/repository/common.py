"""Shared helpers for repository modules: year validation and date-range reads."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from setup.setup_db import read_db, validate_year

# Dollar amount as accepted on write (converted with setup.money.to_cents).
Money = float | int | str

# A row is active in [range_start, range_end] when it started on/before the
# range end and is open-ended ('') or ends on/after the range start. Shared by
# recurring_expenses and salary, which both span years.
_ACTIVE_IN_RANGE = "start_date <= ? AND (end_date = '' OR end_date >= ?)"


def year_of(iso_date: str) -> int:
    """Return the (validated) year of a row dated ``iso_date``.

    Raises ValueError for a malformed date or an out-of-range year.
    """
    return validate_year(str(iso_date)[:4])


def active_rows(
    table: str,
    columns: Sequence[str],
    range_start: str,
    range_end: str,
) -> list[tuple[Any, ...]]:
    """Return ``columns`` of every ``table`` row active in the date range.

    Read-only. ``table`` and ``columns`` are internal identifiers, never user
    input.
    """
    select = ", ".join(columns)
    with read_db() as conn:
        return conn.execute(
            f"SELECT {select} FROM {table} WHERE {_ACTIVE_IN_RANGE} ORDER BY id",
            (range_end, range_start),
        ).fetchall()
