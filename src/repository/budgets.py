"""Per-category monthly budgets (per year) and the budget-alert email log."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import closing
from typing import Any

from repository.common import Money, deleted_stamp, live_where
from setup.money import from_cents, to_cents
from setup.setup_db import database_exists, get_db, read_db


def list_budgets(year: int, ordered: bool = True) -> list[tuple[int, str, float]]:
    """Return ``(id, category, monthly_amount)`` rows (dollars) for ``year``.

    ``ordered`` sorts by category; otherwise rows come in insertion order.
    Read-only: with no database yet this returns no rows.
    """
    where = live_where("year = ?")
    sql = f"SELECT id, category, monthly_amount FROM budgets WHERE {where}"
    sql += " ORDER BY category" if ordered else " ORDER BY id"
    with read_db() as conn:
        return [
            (bid, cat, from_cents(amt)) for bid, cat, amt in conn.execute(sql, (year,))
        ]


def carry_over(year: int) -> int:
    """Copy last year's budgets into ``year``, once; return how many.

    Only an empty year is filled, so budgets already set for it are never added
    to. The ``schema_meta`` marker keeps budgets removed later from coming back.
    """
    if not database_exists():
        return 0
    key = f"budgets_carried_{year}"
    with read_db() as conn:
        due = conn.execute(
            f"SELECT 1 FROM budgets WHERE {live_where('year = ?')} "
            "AND NOT EXISTS (SELECT 1 FROM budgets WHERE year = ?) "
            "AND NOT EXISTS (SELECT 1 FROM schema_meta WHERE key = ?) LIMIT 1",
            (year - 1, year, key),
        ).fetchone()
    if not due:
        return 0
    with closing(get_db()) as conn:
        # Writing the marker first takes the lock: a second request at the same
        # moment finds it there and copies nothing.
        marked = conn.execute(
            "INSERT OR IGNORE INTO schema_meta (key, value) VALUES (?, ?)",
            (key, deleted_stamp()),
        ).rowcount
        copied = 0
        if marked:
            copied = conn.execute(
                "INSERT OR IGNORE INTO budgets (year, category, monthly_amount) "
                "SELECT ?, category, monthly_amount FROM budgets "
                f"WHERE {live_where('year = ?')} ORDER BY id",
                (year, year - 1),
            ).rowcount
        conn.commit()
    return copied


def progress(
    budget_rows: Sequence[tuple[int, str, float]], spent: Mapping[str, float]
) -> list[dict[str, Any]]:
    """Return one progress entry per budget: id, category, budget, spent, pct, color.

    ``pct`` is the real percentage (it can pass 100); only the bar's width is
    capped, by the page's script. ``color`` is a Bootstrap ``bg-*`` class:
    green under 60%, amber under 90%, red from 90%.
    """
    entries: list[dict[str, Any]] = []
    for bid, category, amount in budget_rows:
        used = spent.get(category, 0) or 0
        pct = round(used / amount * 100, 1) if amount else 0
        color = (
            "bg-success" if pct < 60 else ("bg-warning" if pct < 90 else "bg-danger")
        )
        entries.append(
            {
                "id": bid,
                "category": category,
                "budget": amount,
                "spent": used,
                "pct": pct,
                "color": color,
            }
        )
    return entries


def upsert_budget(year: int, category: str, monthly_amount: Money) -> None:
    """Create or replace ``category``'s monthly budget for ``year``.

    ``UNIQUE (year, category)`` also covers soft-deleted rows, so re-adding a
    category whose budget is in "Recently deleted" revives that row (same id,
    ``deleted_at`` cleared) with the new amount instead of inserting a second
    one; it then no longer appears under "Recently deleted".
    """
    cents = to_cents(monthly_amount)
    with closing(get_db()) as conn:
        conn.execute(
            "INSERT INTO budgets (year, category, monthly_amount) VALUES (?, ?, ?) "
            "ON CONFLICT(year, category) DO UPDATE "
            "SET monthly_amount = excluded.monthly_amount, deleted_at = NULL",
            (year, category, cents),
        )
        conn.commit()


def delete_budget(year: int, budget_id: int) -> bool:
    """Soft-delete ``year``'s budget ``budget_id`` (set ``deleted_at``).

    Returns False when there is no such live budget.
    """
    if not database_exists():
        return False
    with closing(get_db()) as conn:
        cursor = conn.execute(
            f"UPDATE budgets SET deleted_at = ? WHERE id = ? AND "
            f"{live_where('year = ?')}",
            (deleted_stamp(), budget_id, year),
        )
        if cursor.rowcount == 0:
            return False
        conn.commit()
    return True


def record_alerts(
    period: str,
    threshold: float,
    sent_at: str,
    categories: Sequence[str],
) -> list[str]:
    """Log alerts for ``period`` and return the categories not logged before.

    Deduped by ``UNIQUE(category, period)`` + ``INSERT OR IGNORE``, so each
    category is alerted at most once per period.
    """
    new: list[str] = []
    with closing(get_db()) as conn:
        for category in categories:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO budget_alert_log "
                "(category, period, threshold, sent_at) VALUES (?, ?, ?, ?)",
                (category, period, threshold, sent_at),
            )
            if cursor.rowcount == 1:
                new.append(category)
        conn.commit()
    return new


def forget_alerts(period: str, categories: Sequence[str]) -> None:
    """Remove log rows so the alerts are retried (e.g. after a failed send)."""
    with closing(get_db()) as conn:
        conn.executemany(
            "DELETE FROM budget_alert_log WHERE category = ? AND period = ?",
            [(category, period) for category in categories],
        )
        conn.commit()
