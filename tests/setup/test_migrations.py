"""Real-SQLite integration tests for the migration runner."""

import logging
import sqlite3
from unittest.mock import patch

import pytest

from setup.migrations import MIGRATIONS, MigrationSafetyError, apply_migrations

HEAD = MIGRATIONS[-1][0]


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


def _create_base_tables(conn):
    """Create the pre-Phase-4 base tables that get_db() guarantees exist.

    Migrations assume all four money-bearing tables are present (get_db creates
    them before calling apply_migrations), so tests must do the same.
    """
    conn.execute(
        "CREATE TABLE salary ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "start_date TEXT, end_date TEXT, amount REAL)"
    )
    conn.execute(
        "CREATE TABLE expenses ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, category TEXT, "
        "item TEXT, location TEXT, price REAL, currency TEXT, price_sgd REAL)"
    )
    conn.execute(
        "CREATE TABLE recurring_expenses ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, start_date TEXT, end_date TEXT, "
        "category TEXT, item TEXT, location TEXT, ori_price REAL, "
        "currency TEXT, price_sgd REAL)"
    )
    conn.execute(
        "CREATE TABLE budgets ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "category TEXT UNIQUE NOT NULL, monthly_amount REAL NOT NULL)"
    )


def test_real_migration_adds_salary_columns(fresh_conn):
    """The real MIGRATIONS list adds ori_amount + currency to salary.

    Simulates the pre-Phase-4 salary schema, then runs the actual MIGRATIONS
    list (not a mock) and verifies the new columns exist and user_version
    advances. Migration v2 also converts money to integer cents.
    """
    _create_base_tables(fresh_conn)
    fresh_conn.execute(
        "INSERT INTO salary (start_date, end_date, amount) VALUES (?, ?, ?)",
        ("2025-01-01", "", 5000.0),
    )
    fresh_conn.commit()

    apply_migrations(fresh_conn)

    columns = {r[1] for r in fresh_conn.execute("PRAGMA table_info(salary)").fetchall()}
    assert "ori_amount" in columns
    assert "currency" in columns
    assert fresh_conn.execute("PRAGMA user_version").fetchone()[0] >= 2

    # The legacy SGD amount is converted to cents (5000.00 -> 500000); the
    # newly-added columns are NULL (NULL * 100 stays NULL).
    row = fresh_conn.execute(
        "SELECT amount, ori_amount, currency FROM salary WHERE start_date = ?",
        ("2025-01-01",),
    ).fetchone()
    assert row == (500000, None, None)


def test_migration_v2_converts_money_to_cents(fresh_conn):
    """Migration v2 multiplies every money column by 100 across all tables."""
    _create_base_tables(fresh_conn)
    # Simulate a DB already at version 1: the v1 salary columns exist and only
    # the cents migration (v2) should run.
    fresh_conn.execute("ALTER TABLE salary ADD COLUMN ori_amount REAL")
    fresh_conn.execute("ALTER TABLE salary ADD COLUMN currency TEXT")
    fresh_conn.execute("PRAGMA user_version = 1")
    fresh_conn.execute(
        "INSERT INTO expenses (date, price, currency, price_sgd) VALUES (?, ?, ?, ?)",
        ("2025-05-01", 12.34, "SGD", 12.34),
    )
    fresh_conn.execute(
        "INSERT INTO recurring_expenses (start_date, ori_price, price_sgd) "
        "VALUES (?, ?, ?)",
        ("2025-01-01", 60.0, 5.0),
    )
    fresh_conn.execute(
        "INSERT INTO salary (start_date, amount, ori_amount) VALUES (?, ?, ?)",
        ("2025-01-01", 5000.0, 4000.0),
    )
    fresh_conn.execute(
        "INSERT INTO budgets (category, monthly_amount) VALUES (?, ?)",
        ("Food", 500.0),
    )
    fresh_conn.commit()

    apply_migrations(fresh_conn)

    assert fresh_conn.execute("PRAGMA user_version").fetchone()[0] == HEAD
    assert fresh_conn.execute("SELECT price, price_sgd FROM expenses").fetchone() == (
        1234,
        1234,
    )
    assert fresh_conn.execute(
        "SELECT ori_price, price_sgd FROM recurring_expenses"
    ).fetchone() == (6000, 500)
    assert fresh_conn.execute("SELECT amount, ori_amount FROM salary").fetchone() == (
        500000,
        400000,
    )
    budget_amt = fresh_conn.execute("SELECT monthly_amount FROM budgets").fetchone()[0]
    assert budget_amt == 50000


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


# --- cents-migration safety guard (v2) -----------------------------------


def _money_snapshot(conn):
    return {
        "expenses": conn.execute(
            "SELECT price, typeof(price), price_sgd FROM expenses ORDER BY id"
        ).fetchall(),
        "recurring": conn.execute(
            "SELECT ori_price, price_sgd FROM recurring_expenses ORDER BY id"
        ).fetchall(),
        "salary": conn.execute(
            "SELECT amount, ori_amount FROM salary ORDER BY id"
        ).fetchall(),
        "budgets": conn.execute(
            "SELECT monthly_amount FROM budgets ORDER BY id"
        ).fetchall(),
    }


def _seed_v1_dollars(conn):
    """A v1 (pre-cents) DB: REAL dollar money, salary currency columns present."""
    _create_base_tables(conn)
    conn.execute("ALTER TABLE salary ADD COLUMN ori_amount REAL")
    conn.execute("ALTER TABLE salary ADD COLUMN currency TEXT")
    conn.execute("PRAGMA user_version = 1")
    conn.execute(
        "INSERT INTO expenses (date, price, currency, price_sgd) VALUES (?, ?, ?, ?)",
        ("2025-05-01", 30, "SGD", 30),
    )
    conn.execute(
        "INSERT INTO budgets (category, monthly_amount) VALUES (?, ?)", ("Food", 500)
    )
    conn.commit()


def test_real_columns_store_integers_as_real(fresh_conn):
    """Premise of the guard: REAL affinity makes typeof() 'real' for any number.

    So cents written by the current code are indistinguishable by typeof()
    from whole-dollar legacy values; the guard must not rely on it alone.
    """
    _create_base_tables(fresh_conn)
    fresh_conn.execute(
        "INSERT INTO expenses (price, price_sgd) VALUES (?, ?)", (30, 1234)
    )
    row = fresh_conn.execute(
        "SELECT typeof(price), typeof(price_sgd) FROM expenses"
    ).fetchone()
    assert row == ("real", "real")


def test_whole_dollar_legacy_values_are_converted(fresh_conn):
    """Integral REAL legacy dollars (30.0, no marker) are still converted x100."""
    _seed_v1_dollars(fresh_conn)
    apply_migrations(fresh_conn)
    assert fresh_conn.execute("SELECT price, price_sgd FROM expenses").fetchone() == (
        3000,
        3000,
    )
    assert fresh_conn.execute("SELECT monthly_amount FROM budgets").fetchone() == (
        50000,
    )


def test_head_writes_cents_marker(fresh_conn):
    """Reaching head records money_unit = cents as table data."""
    _create_base_tables(fresh_conn)
    apply_migrations(fresh_conn)
    assert fresh_conn.execute(
        "SELECT value FROM schema_meta WHERE key = 'money_unit'"
    ).fetchone() == ("cents",)


@pytest.mark.parametrize("reset_to", [0, 1])
def test_reset_user_version_on_cents_db_skips_conversion(fresh_conn, caplog, reset_to):
    """A cents DB whose user_version was reset is not multiplied again."""
    _create_base_tables(fresh_conn)
    apply_migrations(fresh_conn)  # at head, marker written
    fresh_conn.execute(
        "INSERT INTO expenses (date, price, price_sgd) "
        "VALUES ('2025-01-01', 1234, 1234)"
    )
    fresh_conn.execute(
        "INSERT INTO salary (start_date, amount, ori_amount) "
        "VALUES ('2025-01-01', 500000, 400000)"
    )
    fresh_conn.execute(f"PRAGMA user_version = {reset_to}")
    fresh_conn.commit()

    with caplog.at_level(logging.WARNING, logger="setup.migrations"):
        apply_migrations(fresh_conn)

    assert fresh_conn.execute("PRAGMA user_version").fetchone()[0] == HEAD
    assert fresh_conn.execute("SELECT price, price_sgd FROM expenses").fetchone() == (
        1234,
        1234,
    )
    assert fresh_conn.execute("SELECT amount, ori_amount FROM salary").fetchone() == (
        500000,
        400000,
    )
    assert "skipping the x100 conversion" in caplog.text


def test_integer_typed_money_is_treated_as_cents(fresh_conn, caplog):
    """Integer-typed values (a table rebuilt without REAL affinity) are cents."""
    _seed_v1_dollars(fresh_conn)
    fresh_conn.execute("DELETE FROM expenses")
    fresh_conn.execute("DELETE FROM budgets")
    fresh_conn.execute("DROP TABLE budgets")
    fresh_conn.execute(
        "CREATE TABLE budgets (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "category TEXT UNIQUE NOT NULL, monthly_amount INTEGER NOT NULL)"
    )
    fresh_conn.execute(
        "INSERT INTO budgets (category, monthly_amount) VALUES ('Food', 50000)"
    )
    fresh_conn.commit()

    with caplog.at_level(logging.WARNING, logger="setup.migrations"):
        apply_migrations(fresh_conn)

    assert fresh_conn.execute("SELECT monthly_amount FROM budgets").fetchone() == (
        50000,
    )
    assert "tables budgets" in caplog.text


def _assert_refused_untouched(conn, match):
    before = _money_snapshot(conn)
    with pytest.raises(MigrationSafetyError, match=match) as excinfo:
        apply_migrations(conn)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
    assert _money_snapshot(conn) == before
    return excinfo.value


def test_integer_and_real_mix_refuses_and_leaves_data(fresh_conn):
    """Integer-typed cents next to REAL money: refuse, roll back, name the table."""
    _seed_v1_dollars(fresh_conn)
    fresh_conn.execute("DROP TABLE budgets")
    fresh_conn.execute(
        "CREATE TABLE budgets (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "category TEXT UNIQUE NOT NULL, monthly_amount NOT NULL)"
    )
    fresh_conn.execute(
        "INSERT INTO budgets (category, monthly_amount) "
        "VALUES ('Food', 50000), ('Fun', 12.5)"
    )
    fresh_conn.commit()
    err = _assert_refused_untouched(fresh_conn, "integer-typed money")
    assert "budgets" in str(err)
    assert "test.db" in str(err)
    assert isinstance(err, sqlite3.DatabaseError)


def test_fractional_values_with_cents_marker_refuses(fresh_conn):
    """Dollar-looking values in a file marked as cents: refuse, data untouched."""
    _seed_v1_dollars(fresh_conn)
    fresh_conn.execute(
        "CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    fresh_conn.execute("INSERT INTO schema_meta VALUES ('money_unit', 'cents')")
    fresh_conn.execute(
        "INSERT INTO expenses (date, price, price_sgd) "
        "VALUES ('2025-02-01', 12.34, 12.34)"
    )
    fresh_conn.commit()
    err = _assert_refused_untouched(fresh_conn, "contradict")
    assert "expenses" in str(err)


def test_non_numeric_money_refuses(fresh_conn):
    """Text in a money column is neither unit: refuse."""
    _seed_v1_dollars(fresh_conn)
    fresh_conn.execute(
        "INSERT INTO salary (start_date, amount) VALUES ('2025-01-01', 'lots')"
    )
    fresh_conn.commit()
    err = _assert_refused_untouched(fresh_conn, "non-numeric")
    assert "salary" in str(err)


def test_refusal_rolls_back_earlier_steps(fresh_conn):
    """A refusal at v2 also undoes v1 from the same run (user_version stays 0)."""
    _create_base_tables(fresh_conn)
    fresh_conn.execute(
        "INSERT INTO salary (start_date, amount) VALUES ('2025-01-01', 'lots')"
    )
    fresh_conn.commit()
    with pytest.raises(MigrationSafetyError):
        apply_migrations(fresh_conn)
    assert fresh_conn.execute("PRAGMA user_version").fetchone()[0] == 0
    columns = {r[1] for r in fresh_conn.execute("PRAGMA table_info(salary)")}
    assert "currency" not in columns


def test_empty_tables_migrate_to_head(fresh_conn):
    """A fresh DB with no rows migrates straight to head."""
    _create_base_tables(fresh_conn)
    apply_migrations(fresh_conn)
    assert fresh_conn.execute("PRAGMA user_version").fetchone()[0] == HEAD


def test_at_head_does_not_scan(fresh_conn):
    """At head, apply_migrations returns before any data inspection or lock."""
    _create_base_tables(fresh_conn)
    apply_migrations(fresh_conn)
    statements = []
    fresh_conn.set_trace_callback(statements.append)
    with patch("setup.migrations._profile_money") as profile:
        apply_migrations(fresh_conn)
    fresh_conn.set_trace_callback(None)
    profile.assert_not_called()
    assert statements == ["PRAGMA user_version"]


def test_missing_money_table_is_skipped(fresh_conn):
    """A DB lacking one money table still converts the tables it has."""
    _seed_v1_dollars(fresh_conn)
    fresh_conn.execute("DROP TABLE budgets")
    fresh_conn.commit()
    apply_migrations(fresh_conn)
    assert fresh_conn.execute("SELECT price FROM expenses").fetchone() == (3000,)


# --- v4: soft delete (deleted_at) ------------------------------------------

_SOFT_DELETE_TABLES = ("expenses", "recurring_expenses", "budgets")


def _columns(conn, table):
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def test_soft_delete_migration_on_fresh_db(fresh_conn):
    """A fresh DB reaches HEAD with deleted_at on the three soft-delete tables."""
    _create_base_tables(fresh_conn)
    apply_migrations(fresh_conn)
    assert HEAD >= 4
    assert fresh_conn.execute("PRAGMA user_version").fetchone()[0] == HEAD
    for table in _SOFT_DELETE_TABLES:
        assert "deleted_at" in _columns(fresh_conn, table)
    assert "deleted_at" not in _columns(fresh_conn, "salary")


def test_soft_delete_migration_on_db_at_previous_head(fresh_conn):
    """A DB at v3 with data gains deleted_at; existing rows stay live (NULL)."""
    _create_base_tables(fresh_conn)
    with patch("setup.migrations.MIGRATIONS", MIGRATIONS[:3]):
        apply_migrations(fresh_conn)
    assert fresh_conn.execute("PRAGMA user_version").fetchone()[0] == 3
    fresh_conn.execute(
        "INSERT INTO expenses (date, category, item, location, price, currency, "
        "price_sgd) VALUES ('2025-01-01', 'Food', 'x', 'y', 100, 'SGD', 100)"
    )
    fresh_conn.execute(
        "INSERT INTO budgets (category, monthly_amount) VALUES ('Food', 5000)"
    )
    fresh_conn.commit()
    assert "deleted_at" not in _columns(fresh_conn, "expenses")

    apply_migrations(fresh_conn)

    assert fresh_conn.execute("PRAGMA user_version").fetchone()[0] == HEAD
    for table in _SOFT_DELETE_TABLES:
        assert "deleted_at" in _columns(fresh_conn, table)
    assert fresh_conn.execute("SELECT price, deleted_at FROM expenses").fetchall() == [
        (100, None)
    ]
    assert fresh_conn.execute(
        "SELECT monthly_amount, deleted_at FROM budgets"
    ).fetchall() == [(5000, None)]


def test_soft_delete_migration_is_idempotent_after_version_reset(fresh_conn):
    """Re-running v4 (user_version reset to 3) does not fail on the column."""
    _create_base_tables(fresh_conn)
    apply_migrations(fresh_conn)
    fresh_conn.execute("PRAGMA user_version = 3")
    apply_migrations(fresh_conn)
    assert fresh_conn.execute("PRAGMA user_version").fetchone()[0] == HEAD
    assert _columns(fresh_conn, "expenses").count("deleted_at") == 1


def test_soft_delete_migration_skips_missing_tables(fresh_conn):
    """Hand-built DBs without some tables still migrate (only salary here)."""
    fresh_conn.execute(
        "CREATE TABLE salary (id INTEGER PRIMARY KEY, start_date TEXT, "
        "end_date TEXT, amount REAL)"
    )
    apply_migrations(fresh_conn)
    assert fresh_conn.execute("PRAGMA user_version").fetchone()[0] == HEAD


def _recurring_at_v6(conn):
    """A v6 DB: fixed-term rows hold the total over their months."""
    _create_base_tables(conn)
    with patch("setup.migrations.MIGRATIONS", MIGRATIONS[:6]):
        apply_migrations(conn)
    conn.executemany(
        "INSERT INTO recurring_expenses (start_date, end_date, ori_price, price_sgd)"
        " VALUES (?, ?, ?, ?)",
        [
            ("2025-01-15", "2025-12-01", 12000, 1000),
            ("2025-11-01", "2026-02-28", 10000, 2500),
            ("2025-01-01", "2025-03-31", 1000, 333),  # does not divide evenly
            ("2025-01-01", "", 6000, 6000),
            ("2025-01-01", None, 7000, 7000),
        ],
    )
    conn.commit()


_MONTHLY = [(1000, 1000), (2500, 2500), (333, 333), (6000, 6000), (7000, 7000)]


def test_recurring_totals_become_monthly(fresh_conn):
    """v7 divides fixed-term totals by their months; price_sgd is untouched."""
    _recurring_at_v6(fresh_conn)
    apply_migrations(fresh_conn)
    assert (
        fresh_conn.execute(
            "SELECT ori_price, price_sgd FROM recurring_expenses ORDER BY id"
        ).fetchall()
        == _MONTHLY
    )


def test_recurring_monthly_migration_never_divides_twice(fresh_conn):
    """A reset user_version re-runs v7 as a no-op (schema_meta marker)."""
    _recurring_at_v6(fresh_conn)
    apply_migrations(fresh_conn)
    fresh_conn.execute("PRAGMA user_version = 6")
    apply_migrations(fresh_conn)
    assert (
        fresh_conn.execute(
            "SELECT ori_price, price_sgd FROM recurring_expenses ORDER BY id"
        ).fetchall()
        == _MONTHLY
    )
