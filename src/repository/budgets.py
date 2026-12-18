"""Per-category monthly budgets and the budget-alert email log."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import closing

from repository.common import Money
from setup.money import from_cents, to_cents
from setup.setup_db import db_exists, get_db, read_db


def list_budgets(year: int, ordered: bool = True) -> list[tuple[int, str, float]]:
    """Return ``(id, category, monthly_amount)`` rows (dollars) for ``year``.

    ``ordered`` sorts by category; otherwise rows come in storage order.
    Read-only: a missing year file yields no rows.
    """
    sql = "SELECT id, category, monthly_amount FROM budgets"
    if ordered:
        sql += " ORDER BY category"
    with read_db(year) as conn:
        return [(bid, cat, from_cents(amt)) for bid, cat, amt in conn.execute(sql)]


def upsert_budget(year: int, category: str, monthly_amount: Money) -> None:
    """Create or replace ``category``'s monthly budget in ``year``'s file."""
    cents = to_cents(monthly_amount)
    with closing(get_db(year)) as conn:
        conn.execute(
            "INSERT INTO budgets (category, monthly_amount) VALUES (?, ?) "
            "ON CONFLICT(category) DO UPDATE "
            "SET monthly_amount = excluded.monthly_amount",
            (category, cents),
        )
        conn.commit()


def delete_budget(year: int, budget_id: int) -> bool:
    """Delete a budget; return False when it (or the year file) does not exist."""
    if not db_exists(year):
        return False
    with closing(get_db(year)) as conn:
        cursor = conn.execute("DELETE FROM budgets WHERE id = ?", (budget_id,))
        if cursor.rowcount == 0:
            return False
        conn.commit()
    return True


def record_alerts(
    year: int,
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
    with closing(get_db(year)) as conn:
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


def forget_alerts(year: int, period: str, categories: Sequence[str]) -> None:
    """Remove log rows so the alerts are retried (e.g. after a failed send)."""
    with closing(get_db(year)) as conn:
        conn.executemany(
            "DELETE FROM budget_alert_log WHERE category = ? AND period = ?",
            [(category, period) for category in categories],
        )
        conn.commit()
