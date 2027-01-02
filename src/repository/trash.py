"""Soft-deleted rows ("Recently deleted"): list, restore and permanent purge.

Deleting an expense, recurring expense or budget only sets its ``deleted_at``
(UTC, :data:`repository.common.DELETED_AT_FORMAT`); every other read filters
those rows out (:data:`repository.common.LIVE`). This module is the only one
that reads them. Rows deleted more than :data:`RETENTION_DAYS` days ago are
hard-deleted by :func:`purge_expired`, which the app runs at startup and on
each load of the dashboard and of ``/deleted``.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta

from repository import common
from repository.common import deleted_stamp
from setup.home_currency import home_currency
from setup.money import from_cents
from setup.setup_db import database_exists, get_db, read_db

# Soft-deleted rows older than this are removed for good.
RETENTION_DAYS = 30

# Item kind (as used in URLs and JSON) -> table.
KINDS: dict[str, str] = {
    "expense": "expenses",
    "recurring": "recurring_expenses",
    "budget": "budgets",
}

_DELETED = "deleted_at IS NOT NULL"


@dataclass(frozen=True)
class DeletedItem:
    """One soft-deleted row, shaped for the "Recently deleted" page (dollars)."""

    kind: str
    id: int
    # Expense date / recurring start date / budget year, for display.
    when: str
    category: str
    description: str
    amount: float
    currency: str
    deleted_at: str


def _table(kind: str) -> str:
    try:
        return KINDS[kind]
    except KeyError:
        raise ValueError(f"Unknown item type: {kind!r}") from None


def list_deleted() -> list[DeletedItem]:
    """Return every soft-deleted row of every kind, most recently deleted first."""
    items: list[DeletedItem] = []
    with read_db() as conn:
        for row in conn.execute(
            "SELECT id, date, category, item, location, price, currency, deleted_at "
            f"FROM expenses WHERE {_DELETED}"
        ):
            rid, date, cat, item, loc, price, cur, deleted_at = row
            items.append(
                DeletedItem(
                    "expense",
                    rid,
                    str(date or ""),
                    cat or "",
                    _describe(item, loc),
                    from_cents(price),
                    cur or "",
                    deleted_at,
                )
            )
        for row in conn.execute(
            "SELECT id, start_date, end_date, category, item, location, ori_price, "
            f"currency, deleted_at FROM recurring_expenses WHERE {_DELETED}"
        ):
            rid, start, end, cat, item, loc, price, cur, deleted_at = row
            span = f"{start or ''} to {end or 'open-ended'}"
            items.append(
                DeletedItem(
                    "recurring",
                    rid,
                    span,
                    cat or "",
                    _describe(item, loc),
                    from_cents(price),
                    cur or "",
                    deleted_at,
                )
            )
        for rid, year, cat, amount, deleted_at in conn.execute(
            "SELECT id, year, category, monthly_amount, deleted_at "
            f"FROM budgets WHERE {_DELETED}"
        ):
            items.append(
                DeletedItem(
                    "budget",
                    rid,
                    str(year),
                    cat or "",
                    "Monthly budget",
                    from_cents(amount),
                    home_currency(),
                    deleted_at,
                )
            )
    items.sort(key=lambda i: (i.deleted_at, i.kind, i.id), reverse=True)
    return items


def _describe(item: str | None, location: str | None) -> str:
    return " @ ".join(part for part in (item, location) if part)


def restore(kind: str, item_id: int) -> bool:
    """Clear ``deleted_at`` on a soft-deleted row; False if there is none.

    Never conflicts: a budget's ``UNIQUE (year, category)`` includes deleted
    rows, so a re-added budget revives the deleted row rather than adding a
    second one (see :func:`repository.budgets.upsert_budget`).
    """
    return _update_deleted(
        f"UPDATE {_table(kind)} SET deleted_at = NULL WHERE id = ? AND {_DELETED}",
        item_id,
    )


def purge(kind: str, item_id: int) -> bool:
    """Permanently delete a soft-deleted row; False if there is none.

    Live rows are never touched (delete them first).
    """
    return _update_deleted(
        f"DELETE FROM {_table(kind)} WHERE id = ? AND {_DELETED}", item_id
    )


def _update_deleted(sql: str, item_id: int) -> bool:
    if not database_exists():
        return False
    with closing(get_db()) as conn:
        cursor = conn.execute(sql, (item_id,))
        if cursor.rowcount == 0:
            return False
        conn.commit()
    return True


def purge_cutoff(now: datetime | None = None, days: int = RETENTION_DAYS) -> str:
    """Return the ``deleted_at`` value before which rows are purged."""
    # common.utc_now (not an imported copy): tests move one clock for all.
    moment = now if now is not None else common.utc_now()
    return deleted_stamp(moment - timedelta(days=days))


def purge_expired(now: datetime | None = None, days: int = RETENTION_DAYS) -> int:
    """Hard-delete rows soft-deleted more than ``days`` days before ``now``.

    Returns the number of rows removed. Cheap when there is nothing to do: a
    read-only probe runs first and the write lock is only taken when some row
    is due. Never creates the database.
    """
    if not database_exists():
        return 0
    cutoff = purge_cutoff(now, days)
    expired = f"{_DELETED} AND deleted_at < ?"
    with read_db() as conn:
        due = any(
            conn.execute(
                f"SELECT 1 FROM {table} WHERE {expired} LIMIT 1", (cutoff,)
            ).fetchone()
            for table in KINDS.values()
        )
    if not due:
        return 0
    removed = 0
    with closing(get_db()) as conn:
        for table in KINDS.values():
            removed += conn.execute(
                f"DELETE FROM {table} WHERE {expired}", (cutoff,)
            ).rowcount
        conn.commit()
    return removed
