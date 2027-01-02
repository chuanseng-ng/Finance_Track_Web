"""The app's SQLite database: one file, ``finance.db``, in the data directory.

An account added by the admin (:mod:`repository.accounts`) has its own
``finance.db`` in ``users/<id>/``; :func:`db_path` picks the file from the
session, so no query can reach another person's rows.

Every table lives in this one file. Rows are filed by the dates they carry
(an expense's ``date``, a recurring row's ``start_date``), and budgets carry
an explicit ``year`` column, so "a year" is a filter, not a file.

Older versions kept one ``expenses_{year}.db`` file per year. The first time
the database is opened (normally at startup, see :func:`ensure_database`) any
such files are merged into ``finance.db`` once; see :mod:`setup.legacy_merge`.

Write paths use :func:`get_db`, which creates the file. Read paths use
:func:`read_db`, which never creates it: with no database yet (and nothing to
merge) reads see an empty in-memory schema.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from collections.abc import Generator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from flask import has_request_context, session
from flask_babel import gettext

from setup import clock
from setup.migrations import MIGRATIONS, apply_migrations

logger = logging.getLogger(__name__)

# Earliest year accepted anywhere a year is taken from user input.
MIN_YEAR = 2000

DB_FILENAME = "finance.db"

# (resolved path, st_dev, st_ino) of the file get_db() has already set up
# (schema, WAL mode, migrations) in this process. Keyed on the file's identity
# so a deleted (or replaced) file is set up again on its next open.
_INITIALISED: set[tuple[str, int, int]] = set()

# Same, for a file the read path has checked to be at the migration head.
_MIGRATED: set[tuple[str, int, int]] = set()

# Serialises the one-time legacy merge between threads of this process
# (processes are serialised by the merge's own lock file).
_MERGE_THREAD_LOCK = threading.Lock()


def data_root() -> Path:
    """Return the data directory (FINANCE_DB_DIR or <repo>/data), creating it."""
    base = os.environ.get("FINANCE_DB_DIR")
    path = Path(base) if base else Path(__file__).resolve().parents[2] / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    """Return the path of the signed-in person's ``finance.db``.

    That is the data directory's own file for the configured logins and
    outside a request (startup), and ``users/<id>/finance.db`` for an account.
    The file may not exist yet.
    """
    folder = data_root()
    account_id = session.get("account_id") if has_request_context() else None
    if account_id is not None:
        folder = folder / "users" / account_id
        folder.mkdir(parents=True, exist_ok=True)
    return folder / DB_FILENAME


def validate_year(value: Any) -> int:
    """Return ``value`` as an int year, or raise ValueError if it is out of range.

    Valid years are MIN_YEAR through next calendar year. Every route that takes
    a year (query string, JSON body, or derived from a date) goes through this.
    """
    if isinstance(value, bool):
        raise ValueError(gettext("Invalid year"))
    try:
        year = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(gettext("Invalid year")) from None
    max_year = clock.now().year + 1
    if not MIN_YEAR <= year <= max_year:
        raise ValueError(
            gettext(
                "Year must be between %(first)s and %(last)s",
                first=MIN_YEAR,
                last=max_year,
            )
        )
    return year


def month_filter(year: int, month: int | str, column: str = "date") -> tuple[str, str]:
    """Return a (SQL condition, bind value) pair matching one calendar month.

    Filters on year *and* month (``strftime('%Y-%m', col) = 'YYYY-MM'``).
    ``column`` is an internal identifier, never user input.
    """
    try:
        month_int = int(month)
    except (TypeError, ValueError):
        month_int = 0
    if not 1 <= month_int <= 12:
        raise ValueError(gettext("Month must be between 1 and 12"))
    return f"strftime('%Y-%m', {column}) = ?", f"{int(year):04d}-{month_int:02d}"


def _create_schema(conn: sqlite3.Connection) -> None:
    """Create the tables and indexes of ``finance.db`` if they do not exist.

    Money columns hold integer cents (see :mod:`setup.money`). ``schema_meta``
    (the money-unit marker) is created by the migrations, which run next.
    """
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT,
            category TEXT,
            item TEXT,
            location TEXT,
            price INTEGER,
            currency TEXT,
            price_sgd INTEGER);
        CREATE INDEX IF NOT EXISTS idx_expenses_date ON expenses (date);

        CREATE TABLE IF NOT EXISTS recurring_expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            start_date TEXT,
            end_date TEXT,
            category TEXT,
            item TEXT,
            location TEXT,
            ori_price INTEGER,
            currency TEXT,
            price_sgd INTEGER);
        CREATE INDEX IF NOT EXISTS idx_recurring_dates
            ON recurring_expenses (start_date, end_date);

        CREATE TABLE IF NOT EXISTS salary (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            start_date TEXT,
            end_date TEXT,
            amount INTEGER,
            ori_amount INTEGER,
            currency TEXT);
        CREATE INDEX IF NOT EXISTS idx_salary_start ON salary (start_date);

        CREATE TABLE IF NOT EXISTS budgets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            year INTEGER NOT NULL,
            category TEXT NOT NULL,
            monthly_amount INTEGER NOT NULL,
            UNIQUE (year, category));

        CREATE TABLE IF NOT EXISTS budget_alert_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            period TEXT NOT NULL,
            threshold REAL NOT NULL,
            sent_at TEXT NOT NULL,
            UNIQUE (category, period));
        """
    )
    conn.commit()


def _identity(path: Path) -> tuple[str, int, int] | None:
    """Return (resolved path, st_dev, st_ino) of ``path``, or None if absent."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (str(path.resolve()), stat.st_dev, stat.st_ino)


def reset_init_cache() -> None:
    """Forget which DB files have been set up (tests / external file swaps)."""
    _INITIALISED.clear()
    _MIGRATED.clear()


def _schema_head() -> int:
    return MIGRATIONS[-1][0] if MIGRATIONS else 0


def _ensure_merged() -> None:
    """Merge legacy per-year files into ``finance.db`` if that has not happened.

    Cheap when ``finance.db`` exists (one ``stat``). Otherwise the merge runs
    (or is found to be unnecessary) under a thread lock here and a file lock
    in :func:`setup.legacy_merge.merge_legacy_databases`. A failed merge
    raises and leaves the legacy files as they were.
    """
    if db_path().is_file():
        return
    # Imported here: legacy_merge imports this module.
    from setup.legacy_merge import (  # pylint: disable=import-outside-toplevel
        merge_legacy_databases,
    )

    with _MERGE_THREAD_LOCK:
        merge_legacy_databases(db_path().parent)


def ensure_database() -> None:
    """Startup hook: run the one-time legacy merge now (raising on failure).

    Also warns when ``expenses_*.db`` files sit next to an existing
    ``finance.db``: they are not read and are never merged again.
    """
    _ensure_merged()
    if db_path().is_file():
        from setup.legacy_merge import (  # pylint: disable=import-outside-toplevel
            legacy_files,
        )

        stray = legacy_files(db_path().parent)
        if stray:
            logger.warning(
                "Ignoring %d legacy per-year DB file(s) (%s) because %s already "
                "exists; the app only reads %s. To re-run the merge, stop the "
                "app and move %s (and its -wal/-shm files) away.",
                len(stray),
                ", ".join(p.name for p in stray),
                DB_FILENAME,
                DB_FILENAME,
                DB_FILENAME,
            )


def get_db() -> sqlite3.Connection:
    """Open ``finance.db`` for writing, creating the file and tables if absent.

    This is the *write* path. Read-only handlers use :func:`read_db`.

    The one-time setup (``CREATE TABLE IF NOT EXISTS``, WAL mode, migration
    check) runs once per file per process; later opens only set the
    per-connection ``busy_timeout``. Before the file is first created, any
    legacy per-year files are merged into it (:func:`_ensure_merged`).
    """
    _ensure_merged()
    path = db_path()
    conn = sqlite3.connect(str(path))
    try:
        # Per connection: wait (up to 5s) for a busy DB instead of raising
        # "database is locked" immediately.
        conn.execute("PRAGMA busy_timeout = 5000")
        identity = _identity(path)
        if not _is_set_up(conn, identity):
            # journal_mode=WAL is persistent in the file, so once is enough.
            conn.execute("PRAGMA journal_mode = WAL")
            _create_schema(conn)
            apply_migrations(conn)
            identity = _identity(path)
            if identity is not None:
                _INITIALISED.add(identity)
    except BaseException:
        conn.close()
        raise
    return conn


def _is_set_up(conn: sqlite3.Connection, identity: tuple[str, int, int] | None) -> bool:
    """Return True if this file was already set up by get_db() in this process.

    Besides the cached identity, the file must still report the head
    ``user_version``: a file that was deleted and recreated can reuse the old
    inode, but a fresh file is at version 0 and so is set up again.
    """
    if identity is None or identity not in _INITIALISED:
        return False
    version: int = conn.execute("PRAGMA user_version").fetchone()[0]
    return version >= _schema_head()


def database_exists() -> bool:
    """Return True if ``finance.db`` exists (after any pending legacy merge)."""
    _ensure_merged()
    return db_path().is_file()


def _ro_uri(path: Path) -> str:
    """Return a read-only SQLite URI for ``path`` (percent-encoded)."""
    return path.resolve().as_uri() + "?mode=ro"


def _ensure_migrated(path: Path) -> None:
    """Bring an existing ``finance.db`` to the migration head before a read.

    A read-only connection cannot migrate, so the upgrade goes once through the
    write path. Never creates the file.
    """
    identity = _identity(path)
    if identity is None or identity in _INITIALISED or identity in _MIGRATED:
        return
    with closing(sqlite3.connect(_ro_uri(path), uri=True)) as ro:
        version = ro.execute("PRAGMA user_version").fetchone()[0]
    if version < _schema_head():
        get_db().close()
    _MIGRATED.add(identity)


def open_read_db() -> sqlite3.Connection:
    """Open ``finance.db`` read-only; a missing file yields an empty in-memory DB.

    Never creates the file, so a GET on a fresh install does not create an
    empty database. (Legacy per-year files, if any, are merged first.) The
    in-memory fallback has the full (migrated) schema, so callers' queries
    return no rows.
    """
    if not database_exists():
        conn = sqlite3.connect(":memory:")
        _create_schema(conn)
        # Columns added by migrations (e.g. deleted_at) must exist too.
        apply_migrations(conn)
        return conn
    path = db_path()
    _ensure_migrated(path)
    conn = sqlite3.connect(_ro_uri(path), uri=True)
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


@contextmanager
def read_db() -> Generator[sqlite3.Connection, None, None]:
    """Context manager around :func:`open_read_db` that always closes."""
    conn = open_read_db()
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def db_connection() -> Generator[sqlite3.Connection, None, None]:
    """Context manager around :func:`get_db` that always closes."""
    conn = get_db()
    try:
        yield conn
    finally:
        conn.close()
