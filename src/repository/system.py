"""Liveness probe and admin figures for the data layer."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flask_babel import gettext

from repository.common import LIVE, deleted_stamp
from repository.errors import InvalidEdit
from setup.home_currency import HOME_CURRENCY_KEY
from setup.setup_db import db_path, get_db, read_db
from setup.setup_stg import ALERT_EMAIL_KEY


def ping() -> None:
    """Open the DB (creating it if needed) and run a trivial query.

    Raises sqlite3.Error / OSError when the DB is unusable (including a
    refused legacy merge or migration).
    """
    with closing(get_db()) as conn:
        conn.execute("SELECT 1").fetchone()


LAST_IMPORT_KEY = "last_import"
MAX_EMAIL_LENGTH = 254
# One plain address: no spaces, commas or brackets, so it cannot become several
# recipients or another mail header.
_EMAIL_ADDRESS = re.compile(
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"
)


@dataclass(frozen=True)
class Stats:
    """Figures for the admin dashboard."""

    expenses: int
    first_expense: str | None
    last_expense: str | None
    recurring: int
    salaries: int
    budgets: int
    deleted: int
    categories: int
    last_import: str | None
    db_path: str
    db_bytes: int


def stats() -> Stats:
    """Count the live rows of each kind and size up the database file.

    Read-only: with no database yet every count is 0 and the size is 0.
    ``db_bytes`` includes the ``-wal`` file, which holds recent writes.
    """
    with read_db() as conn:

        def one(sql: str) -> Any:
            return conn.execute(sql).fetchone()[0]

        n_expenses, first, last = conn.execute(
            f"SELECT COUNT(*), MIN(date), MAX(date) FROM expenses WHERE {LIVE}"
        ).fetchone()
        deleted = sum(
            one(f"SELECT COUNT(*) FROM {table} WHERE deleted_at IS NOT NULL")
            for table in ("expenses", "recurring_expenses", "budgets")
        )
        row = conn.execute(
            "SELECT value FROM schema_meta WHERE key = ?", (LAST_IMPORT_KEY,)
        ).fetchone()
        result = Stats(
            expenses=n_expenses,
            first_expense=first,
            last_expense=last,
            recurring=one(f"SELECT COUNT(*) FROM recurring_expenses WHERE {LIVE}"),
            salaries=one("SELECT COUNT(*) FROM salary"),
            budgets=one(f"SELECT COUNT(*) FROM budgets WHERE {LIVE}"),
            deleted=deleted,
            categories=one("SELECT COUNT(*) FROM categories"),
            last_import=row[0] if row else None,
            db_path=str(db_path()),
            db_bytes=_file_bytes(db_path()),
        )
    return result


def record_import(cur: sqlite3.Cursor) -> None:
    """Stamp the time of an Excel import (UTC), inside the import's transaction."""
    cur.execute(
        "INSERT OR REPLACE INTO schema_meta (key, value) VALUES (?, ?)",
        (LAST_IMPORT_KEY, deleted_stamp()),
    )


def _has_amounts(conn: sqlite3.Connection) -> bool:
    """True once any amount is stored, soft-deleted rows included."""
    return any(
        conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
        for table in ("expenses", "recurring_expenses", "salary", "budgets")
    )


def home_currency_open() -> bool:
    """True while the home currency can still be chosen (no amounts stored)."""
    with read_db() as conn:
        return not _has_amounts(conn)


def set_home_currency(code: str) -> None:
    """Store the home currency. Refused once any amount is stored: the amounts
    would keep their numbers and silently change their value.
    """
    with closing(get_db()) as conn:
        # Lock first, so no amount can be saved between the check and the write.
        conn.execute("BEGIN IMMEDIATE")
        if _has_amounts(conn):
            raise InvalidEdit(
                gettext(
                    "The home currency is locked because amounts are already saved."
                )
            )
        conn.execute(
            "INSERT OR REPLACE INTO schema_meta (key, value) VALUES (?, ?)",
            (HOME_CURRENCY_KEY, code),
        )
        conn.commit()


def set_alert_email(address: str) -> None:
    """Store where this data's budget alerts are emailed; empty means nowhere."""
    address = address.strip()
    if address and (
        len(address) > MAX_EMAIL_LENGTH or not _EMAIL_ADDRESS.fullmatch(address)
    ):
        raise InvalidEdit(gettext("Enter one email address, such as name@example.com."))
    with closing(get_db()) as conn, conn:
        conn.execute(
            "INSERT OR REPLACE INTO schema_meta (key, value) VALUES (?, ?)",
            (ALERT_EMAIL_KEY, address),
        )


def _file_bytes(path: Path) -> int:
    total = 0
    for p in (path, path.with_name(path.name + "-wal")):
        try:
            total += p.stat().st_size
        except OSError:
            pass
    return total
