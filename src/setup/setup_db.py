"""Module used to create a SQLite database for the expenses and salary data"""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


def _db_dir() -> Path:
    """Return the directory where per-year DB files are stored, creating it if absent."""
    base = os.environ.get("FINANCE_DB_DIR")
    path = Path(base) if base else Path(__file__).resolve().parents[2] / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_db(year):
    """Open expenses_{year}.db from the configured data directory and create tables."""
    db_path = _db_dir() / f"expenses_{year}.db"
    conn = sqlite3.connect(str(db_path))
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
    conn.commit()
    return conn


@contextmanager
def db_connection(year):
    """Context manager that opens a DB connection and guarantees close on exit."""
    conn = get_db(year)
    try:
        yield conn
    finally:
        conn.close()
