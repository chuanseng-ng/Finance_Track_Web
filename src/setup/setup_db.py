"""Module used to create a SQLite database for the expenses and salary data"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from setup.migrations import MIGRATIONS, apply_migrations

# Earliest year accepted anywhere a year is taken from user input.
MIN_YEAR = 2000

# SQLite's default SQLITE_MAX_ATTACHED is 10; stay below it.
ATTACH_BATCH_SIZE = 9

# Resolved path -> (st_dev, st_ino) of files whose schema, WAL mode and
# migrations get_db() has already set up in this process. Keyed on the file's
# identity so a deleted (or replaced) file is set up again on its next open.
_INITIALISED: dict[str, tuple[int, int]] = {}

# Same, for files the read path has checked to be at the migration head.
_MIGRATED: dict[str, tuple[int, int]] = {}


def _db_dir() -> Path:
    """Return directory where per-year DB files are stored, creating it if absent."""
    base = os.environ.get("FINANCE_DB_DIR")
    path = Path(base) if base else Path(__file__).resolve().parents[2] / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _db_path(year: int) -> Path:
    """Return the path of the per-year DB file (it may not exist)."""
    return _db_dir() / f"expenses_{year}.db"


def validate_year(value: Any) -> int:
    """Return ``value`` as an int year, or raise ValueError if it is out of range.

    Valid years are MIN_YEAR through next calendar year. Every route that takes
    a year (query string, JSON body, or derived from a date) goes through this so
    an arbitrary year can never name, or create, a DB file.
    """
    if isinstance(value, bool):
        raise ValueError("Invalid year")
    try:
        year = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("Invalid year") from None
    max_year = datetime.now().year + 1
    if not MIN_YEAR <= year <= max_year:
        raise ValueError(f"Year must be between {MIN_YEAR} and {max_year}")
    return year


def month_filter(year: int, month: int | str, column: str = "date") -> tuple[str, str]:
    """Return a (SQL condition, bind value) pair matching one calendar month.

    Filters on year *and* month (``strftime('%Y-%m', col) = 'YYYY-MM'``), so a
    row whose year does not match its DB file is never counted in another year's
    month. ``column`` is an internal identifier, never user input.
    """
    try:
        month_int = int(month)
    except (TypeError, ValueError):
        month_int = 0
    if not 1 <= month_int <= 12:
        raise ValueError("Month must be between 1 and 12")
    return f"strftime('%Y-%m', {column}) = ?", f"{int(year):04d}-{month_int:02d}"


def _create_schema(conn: sqlite3.Connection) -> None:
    """Create the per-year tables if they do not exist yet."""
    cursor = conn.cursor()
    cursor.execute(
        """CREATE TABLE IF NOT EXISTS expenses (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        date TEXT,
                        category TEXT,
                        item TEXT,
                        location TEXT,
                        price REAL,
                        currency TEXT,
                        price_sgd REAL)"""
    )
    cursor.execute(
        """CREATE TABLE IF NOT EXISTS recurring_expenses (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        start_date TEXT,
                        end_date TEXT,
                        category TEXT,
                        item TEXT,
                        location TEXT,
                        ori_price REAL,
                        currency TEXT,
                        price_sgd REAL)"""
    )
    cursor.execute(
        """CREATE TABLE IF NOT EXISTS salary (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        start_date TEXT,
                        end_date TEXT,
                        amount REAL)"""
    )
    cursor.execute(
        """CREATE TABLE IF NOT EXISTS budgets (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        category TEXT UNIQUE NOT NULL,
                        monthly_amount REAL NOT NULL)"""
    )
    cursor.execute(
        """CREATE TABLE IF NOT EXISTS budget_alert_log (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        category TEXT NOT NULL,
                        period TEXT NOT NULL,
                        threshold REAL NOT NULL,
                        sent_at TEXT NOT NULL,
                        UNIQUE(category, period))"""
    )
    conn.commit()


def _file_identity(path: Path) -> tuple[int, int] | None:
    """Return (st_dev, st_ino) of ``path``, or None when it does not exist."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (stat.st_dev, stat.st_ino)


def reset_init_cache() -> None:
    """Forget which DB files have been set up (tests / external file swaps)."""
    _INITIALISED.clear()
    _MIGRATED.clear()


def _schema_head() -> int:
    return MIGRATIONS[-1][0] if MIGRATIONS else 0


def _is_set_up(
    conn: sqlite3.Connection, key: str, identity: tuple[int, int] | None
) -> bool:
    """Return True if this file was already set up by get_db() in this process.

    Besides the cached (dev, inode), the file must still report the head
    ``user_version``: a file that was deleted and recreated can reuse the old
    inode, but a fresh file is at version 0 and so is set up again.
    """
    if identity is None or _INITIALISED.get(key) != identity:
        return False
    version: int = conn.execute("PRAGMA user_version").fetchone()[0]
    return version >= _schema_head()


def get_db(year: int) -> sqlite3.Connection:
    """Open expenses_{year}.db from the configured data directory and create tables.

    This is the *write* path: it creates the file if absent. Read-only handlers
    must use :func:`read_db` / :func:`query_multi_year` instead.

    The one-time setup (``CREATE TABLE IF NOT EXISTS``, WAL mode, migration
    check) runs once per DB file per process; later opens only set the
    per-connection ``busy_timeout`` and read ``user_version``. The cache is
    keyed on the file's resolved path and identity, so a file that disappears
    (or is replaced) is set up again.
    """
    db_path = _db_path(year)
    key = str(db_path.resolve())
    conn = sqlite3.connect(str(db_path))
    try:
        # Per connection: wait (up to 5s) for a busy DB instead of raising
        # "database is locked" immediately.
        conn.execute("PRAGMA busy_timeout = 5000")
        identity = _file_identity(db_path)
        if not _is_set_up(conn, key, identity):
            # journal_mode=WAL is persistent in the file, so once is enough.
            conn.execute("PRAGMA journal_mode = WAL")
            _create_schema(conn)
            apply_migrations(conn)
            identity = _file_identity(db_path)
            if identity is not None:
                _INITIALISED[key] = identity
    except BaseException:
        conn.close()
        raise
    return conn


def db_exists(year: int) -> bool:
    """Return True if the DB file for ``year`` already exists."""
    return _db_path(year).is_file()


def _ro_uri(path: Path) -> str:
    """Return a read-only SQLite URI for ``path`` (percent-encoded)."""
    return path.resolve().as_uri() + "?mode=ro"


def _ensure_migrated(year: int) -> None:
    """Bring an *existing* year file up to the migration head before a read.

    A read-only connection cannot migrate, so a legacy file (e.g. pre-cents
    REAL dollars) is upgraded once through the write path. Never creates a file.
    """
    path = _db_path(year)
    key = str(path.resolve())
    identity = _file_identity(path)
    if identity is None:
        return
    if identity in (_INITIALISED.get(key), _MIGRATED.get(key)):
        return
    with closing(sqlite3.connect(_ro_uri(path), uri=True)) as ro:
        version = ro.execute("PRAGMA user_version").fetchone()[0]
    if version < _schema_head():
        get_db(year).close()
    _MIGRATED[key] = identity


def open_read_db(year: int) -> sqlite3.Connection:
    """Open the year's DB read-only; a missing file yields an empty in-memory DB.

    Never creates a DB file, so a GET with an arbitrary year cannot litter the
    data directory (and ``list_known_years()``) with junk files. The in-memory
    fallback has the full schema, so callers' queries simply return no rows.
    """
    if not db_exists(year):
        conn = sqlite3.connect(":memory:")
        _create_schema(conn)
        return conn
    _ensure_migrated(year)
    conn = sqlite3.connect(_ro_uri(_db_path(year)), uri=True)
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


@contextmanager
def read_db(year: int) -> Generator[sqlite3.Connection, None, None]:
    """Context manager around :func:`open_read_db` that always closes."""
    conn = open_read_db(year)
    try:
        yield conn
    finally:
        conn.close()


def list_known_years() -> list[int]:
    """Scan the DB directory for expenses_{year}.db files and return sorted years."""
    years = []
    for p in _db_dir().glob("expenses_*.db"):
        parts = p.stem.split("_")  # "expenses_2026" -> ["expenses", "2026"]
        if len(parts) == 2:
            try:
                years.append(int(parts[1]))
            except ValueError:
                pass
    return sorted(years)


def query_multi_year(
    years: Iterable[int],
    build: Callable[[int, str], tuple[str, Sequence[Any]]],
) -> list[tuple[Any, ...]]:
    """Run one SELECT per year file and return all rows (read-only, batched).

    ``build(year, schema)`` returns ``(sql, params)`` for one year, where
    ``schema`` is the attached alias to prefix tables with (``f"{schema}.expenses"``).
    Each part must select the same columns. Missing year files are skipped (no
    file is created). Years are ATTACHed to an in-memory connection in batches
    of ``ATTACH_BATCH_SIZE`` because SQLite allows at most 10 attached databases;
    each batch runs as one ``UNION ALL`` and the rows are concatenated, so any
    aggregation must happen in the caller.
    """
    existing = [y for y in sorted(set(years)) if db_exists(y)]
    rows: list[tuple[Any, ...]] = []
    for i in range(0, len(existing), ATTACH_BATCH_SIZE):
        batch = existing[i : i + ATTACH_BATCH_SIZE]
        with closing(sqlite3.connect(":memory:", uri=True)) as conn:
            conn.execute("PRAGMA busy_timeout = 5000")
            parts: list[str] = []
            params: list[Any] = []
            for year in batch:
                _ensure_migrated(year)
                alias = f"y{year}"
                conn.execute(
                    f"ATTACH DATABASE ? AS {alias}", (_ro_uri(_db_path(year)),)
                )
                sql, part_params = build(year, alias)
                parts.append(sql)
                params.extend(part_params)
            rows.extend(conn.execute(" UNION ALL ".join(parts), params).fetchall())
    return rows


@contextmanager
def db_connection(year: int) -> Generator[sqlite3.Connection, None, None]:
    """Context manager that opens a DB connection and guarantees close on exit."""
    conn = get_db(year)
    try:
        yield conn
    finally:
        conn.close()
