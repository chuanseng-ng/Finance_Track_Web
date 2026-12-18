"""Shared helpers for repository modules: year routing and cross-year reads."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from setup.setup_db import list_known_years, query_multi_year, validate_year

# Dollar amount as accepted on write (converted with setup.money.to_cents).
Money = float | int | str

# A row is active in [range_start, range_end] when it started on/before the
# range end and is open-ended ('') or ends on/after the range start. Shared by
# recurring_expenses and salary, which both span year files.
_ACTIVE_IN_RANGE = "start_date <= ? AND (end_date = '' OR end_date >= ?)"


def year_of(iso_date: str) -> int:
    """Return the (validated) year whose DB file holds a row dated ``iso_date``.

    Raises ValueError for a malformed date or an out-of-range year.
    """
    return validate_year(str(iso_date)[:4])


def active_rows(
    table: str,
    columns: Sequence[str],
    range_start: str,
    range_end: str,
    years: Iterable[int] | None = None,
) -> list[tuple[Any, ...]]:
    """Return ``columns`` of every ``table`` row active in the date range.

    Reads all known year files (or ``years``) read-only via batched ATTACH.
    ``table`` and ``columns`` are internal identifiers, never user input.
    """
    select = ", ".join(columns)
    return query_multi_year(
        list_known_years() if years is None else years,
        lambda _year, schema: (
            f"SELECT {select} FROM {schema}.{table} WHERE {_ACTIVE_IN_RANGE}",
            (range_end, range_start),
        ),
    )
