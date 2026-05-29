"""Real-SQLite integration tests for the migration runner."""

import sqlite3
from unittest.mock import patch

import pytest

from setup.migrations import apply_migrations


@pytest.fixture()
def fresh_conn(tmp_path):
    """Open a real SQLite DB in tmp_path with no tables."""
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(str(db_path))
    yield conn
    conn.close()


def test_apply_migrations_no_ops_when_empty(fresh_conn):
    """apply_migrations is a no-op when MIGRATIONS list is empty."""
    with patch("setup.migrations.MIGRATIONS", []):
        apply_migrations(fresh_conn)
    version = fresh_conn.execute("PRAGMA user_version").fetchone()[0]
    assert version == 0


def test_real_migration_adds_salary_columns(fresh_conn):
    """The real MIGRATIONS list adds ori_amount + currency to salary.

    Simulates the pre-Phase-4 salary schema, then runs the actual MIGRATIONS
    list (not a mock) and verifies the new columns exist and user_version
    advances.
    """
    fresh_conn.execute(
        "CREATE TABLE salary ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "start_date TEXT, end_date TEXT, amount REAL)"
    )
    fresh_conn.execute(
        "INSERT INTO salary (start_date, end_date, amount) VALUES (?, ?, ?)",
        ("2025-01-01", "", 5000.0),
    )
    fresh_conn.commit()

    apply_migrations(fresh_conn)

    columns = {r[1] for r in fresh_conn.execute("PRAGMA table_info(salary)").fetchall()}
    assert "ori_amount" in columns
    assert "currency" in columns
    assert fresh_conn.execute("PRAGMA user_version").fetchone()[0] >= 1

    # Pre-existing rows have NULL for the new columns; the original SGD amount
    # is unchanged.
    row = fresh_conn.execute(
        "SELECT amount, ori_amount, currency FROM salary WHERE start_date = ?",
        ("2025-01-01",),
    ).fetchone()
    assert row == (5000.0, None, None)


def test_apply_migrations_advances_user_version(fresh_conn):
    """A single migration bumps user_version from 0 to the target."""
    migrations = [(1, "CREATE TABLE IF NOT EXISTS _test (id INTEGER PRIMARY KEY)")]
    with patch("setup.migrations.MIGRATIONS", migrations):
        apply_migrations(fresh_conn)
    version = fresh_conn.execute("PRAGMA user_version").fetchone()[0]
    assert version == 1
    tables = {
        r[0]
        for r in fresh_conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert "_test" in tables


def test_apply_migrations_is_idempotent(fresh_conn):
    """Running apply_migrations twice does not re-apply already-applied migrations."""
    migrations = [(1, "CREATE TABLE _test2 (id INTEGER PRIMARY KEY)")]
    with patch("setup.migrations.MIGRATIONS", migrations):
        apply_migrations(fresh_conn)
        apply_migrations(fresh_conn)  # should not raise (table already exists)
    assert fresh_conn.execute("PRAGMA user_version").fetchone()[0] == 1


def test_apply_migrations_applies_pending_only(fresh_conn):
    """Only migrations with target_version > current user_version are applied."""
    fresh_conn.execute("PRAGMA user_version = 2")
    fresh_conn.commit()
    migrations = [
        (1, "CREATE TABLE _should_skip (id INTEGER PRIMARY KEY)"),
        (2, "CREATE TABLE _also_skip (id INTEGER PRIMARY KEY)"),
        (3, "CREATE TABLE _should_run (id INTEGER PRIMARY KEY)"),
    ]
    with patch("setup.migrations.MIGRATIONS", migrations):
        apply_migrations(fresh_conn)
    tables = {
        r[0]
        for r in fresh_conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert "_should_run" in tables
    assert "_should_skip" not in tables
    assert "_also_skip" not in tables
    assert fresh_conn.execute("PRAGMA user_version").fetchone()[0] == 3


def test_apply_migrations_multi_statement_sql(fresh_conn):
    """Multiple semicolon-separated statements in one migration entry all run."""
    sql = (
        "CREATE TABLE _a (id INTEGER PRIMARY KEY);"
        "CREATE TABLE _b (id INTEGER PRIMARY KEY)"
    )
    with patch("setup.migrations.MIGRATIONS", [(1, sql)]):
        apply_migrations(fresh_conn)
    tables = {
        r[0]
        for r in fresh_conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert "_a" in tables
    assert "_b" in tables
