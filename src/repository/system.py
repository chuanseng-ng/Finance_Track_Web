"""Liveness probe for the data layer."""

from __future__ import annotations

from contextlib import closing

from setup.setup_db import get_db


def ping() -> None:
    """Open the DB (creating it if needed) and run a trivial query.

    Raises sqlite3.Error / OSError when the DB is unusable (including a
    refused legacy merge or migration).
    """
    with closing(get_db()) as conn:
        conn.execute("SELECT 1").fetchone()
