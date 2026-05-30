"""Module used to create a SQLite database for the expenses and salary data"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Generator, Iterable
from contextlib import closing, contextmanager
from pathlib import Path

from setup.migrations import apply_migrations


def _db_dir() -> Path:
    """Return directory where per-year DB files are stored, creating it if absent."""
    base = os.environ.get("FINANCE_DB_DIR")
    path = Path(base) if base else Path(__file__).resolve().parents[2] / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_db(year: int) -> sqlite3.Connection:
    """Open expenses_{year}.db from the configured data directory and create tables."""
    db_path = _db_dir() / f"expenses_{year}.db"
    conn = sqlite3.connect(str(db_path))
    # Wait (up to 5s) for a busy DB instead of raising "database is locked"
    # immediately, and use WAL for better read/write concurrency.
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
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
    apply_migrations(conn)
    return conn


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


@contextmanager
def get_multi_year_db(
    years: Iterable[int],
) -> Generator[tuple[sqlite3.Connection, dict[int, str]], None, None]:
    """Open the lowest year's DB as primary and ATTACH the rest as y{year} aliases.

    Ensures every year DB file exists and is migrated before attaching.
    Yields (conn, alias_map) where alias_map maps year -> 'main' or 'y{year}'.
    Callers must not write through attached aliases — writes go through get_db().
    """
    sorted_years = sorted(set(years))
    if not sorted_years:
        raise ValueError("years must be non-empty")

    primary_year = sorted_years[0]
    conn = get_db(primary_year)
    alias_map: dict[int, str] = {primary_year: "main"}
    attached: list[str] = []

    try:
        for year in sorted_years[1:]:
            # Ensure the file exists and is migrated before attaching.
            with closing(get_db(year)):
                pass
            alias = f"y{year}"
            db_path = _db_dir() / f"expenses_{year}.db"
            conn.execute(f"ATTACH DATABASE ? AS {alias}", (str(db_path),))
            alias_map[year] = alias
            attached.append(alias)
        yield conn, alias_map
    finally:
        for alias in attached:
            try:
                conn.execute(f"DETACH DATABASE {alias}")
            except Exception:  # pylint: disable=broad-except
                pass
        conn.close()


@contextmanager
def db_connection(year: int) -> Generator[sqlite3.Connection, None, None]:
    """Context manager that opens a DB connection and guarantees close on exit."""
    conn = get_db(year)
    try:
        yield conn
    finally:
        conn.close()
