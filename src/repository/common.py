"""Shared helpers for repository modules: years, date ranges and soft delete."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from flask_babel import gettext, lazy_gettext

from repository.errors import InvalidEdit
from setup.migrations import SOFT_DELETE_TABLES
from setup.setup_db import read_db, validate_year

# Dollar amount as accepted on write (converted with setup.money.to_cents).
Money = float | int | str

# The one soft-delete filter: a row of a SOFT_DELETE_TABLES table is live while
# deleted_at is NULL. Every read of those tables ANDs this in; only the
# "Recently deleted" queries (repository.trash) look at the other rows.
LIVE = "deleted_at IS NULL"


def live_where(*conditions: str) -> str:
    """Return ``conditions`` joined with AND, plus the :data:`LIVE` filter."""
    return " AND ".join((*conditions, LIVE))


# deleted_at format: UTC, the same shape as SQLite's datetime('now'), so the
# stored text sorts and compares chronologically.
DELETED_AT_FORMAT = "%Y-%m-%d %H:%M:%S"


def utc_now() -> datetime:
    """Return the current UTC time (patched by tests to move the clock)."""
    return datetime.now(timezone.utc)


def deleted_stamp(now: datetime | None = None) -> str:
    """Return the ``deleted_at`` text for ``now`` (default: :func:`utc_now`)."""
    moment = now if now is not None else utc_now()
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime(DELETED_AT_FORMAT)


def deleted_at_iso(stamp: str | None) -> str | None:
    """Return a ``deleted_at`` stamp as ISO-8601 UTC (``...Z``), or None if malformed.

    Used for ``<time datetime>`` so the browser can show the viewer's local time.
    """
    try:
        moment = datetime.strptime(stamp or "", DELETED_AT_FORMAT)
    except ValueError:
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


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
    input. Soft-deleted rows are excluded for tables that have them.
    """
    select = ", ".join(columns)
    where = (
        live_where(_ACTIVE_IN_RANGE)
        if table in SOFT_DELETE_TABLES
        else _ACTIVE_IN_RANGE
    )
    with read_db() as conn:
        return conn.execute(
            f"SELECT {select} FROM {table} WHERE {where} ORDER BY id",
            (range_end, range_start),
        ).fetchall()


# Longest item / location text accepted from a form (the inputs carry the same
# maxlength). Any characters are allowed.
MAX_TEXT_LENGTH = 100
_FIELD_NAMES = {
    "item": lazy_gettext("Item"),
    "location": lazy_gettext("Location"),
    "employer": lazy_gettext("Employer"),
}


def check_text_length(**values: Any) -> None:
    """Raise InvalidEdit if any value is longer than :data:`MAX_TEXT_LENGTH`."""
    for name, value in values.items():
        if len(str(value or "").strip()) > MAX_TEXT_LENGTH:
            raise InvalidEdit(
                gettext(
                    "%(field)s must be at most %(count)s characters.",
                    field=_FIELD_NAMES[name],
                    count=MAX_TEXT_LENGTH,
                )
            )
