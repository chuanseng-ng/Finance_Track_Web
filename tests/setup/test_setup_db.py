"""This module contains tests for the setup_db module (single finance.db)."""

import sqlite3
from contextlib import closing
from datetime import date
from unittest.mock import patch

import pytest

from setup.migrations import MIGRATIONS, MigrationSafetyError
from setup.setup_db import (
    _create_schema,
    data_root,
    database_exists,
    db_connection,
    db_path,
    get_db,
    month_filter,
    read_db,
    reset_init_cache,
    validate_year,
)

HEAD = MIGRATIONS[-1][0]


def test_db_dir_uses_env(monkeypatch, tmp_path):
    """Test that FINANCE_DB_DIR env var controls the DB directory."""
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    assert data_root() == tmp_path
    assert db_path() == tmp_path / "finance.db"


def test_db_dir_default_is_data_folder(monkeypatch):
    """Test that the default DB dir resolves to <repo-root>/data."""
    monkeypatch.delenv("FINANCE_DB_DIR", raising=False)
    result = data_root()
    assert result.name == "data"
    assert result.exists()


def test_get_db_creates_schema_at_head(tmp_db_dir):
    """get_db creates finance.db with every table, the indexes and the marker."""
    with closing(get_db()) as conn:
        names = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'index')"
            )
        }
        assert {
            "expenses",
            "recurring_expenses",
            "salary",
            "budgets",
            "budget_alert_log",
            "schema_meta",
            "idx_expenses_date",
            "idx_recurring_dates",
            "idx_salary_start",
        } <= names
        budget_cols = [r[1] for r in conn.execute("PRAGMA table_info(budgets)")]
        assert budget_cols == ["id", "year", "category", "monthly_amount", "deleted_at"]
        for table in ("expenses", "recurring_expenses"):
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
            assert cols[-1] == "deleted_at"
        salary_cols = [r[1] for r in conn.execute("PRAGMA table_info(salary)")]
        assert salary_cols == [
            "id",
            "start_date",
            "end_date",
            "amount",
            "ori_amount",
            "currency",
            "employer",
        ]
        assert conn.execute("PRAGMA user_version").fetchone()[0] == HEAD
        assert conn.execute(
            "SELECT value FROM schema_meta WHERE key = 'money_unit'"
        ).fetchone() == ("cents",)
    assert sorted(p.name for p in tmp_db_dir.iterdir() if p.suffix == ".db") == [
        "finance.db"
    ]


def test_budgets_unique_per_year_and_category(tmp_db_dir):
    """The same category may have a budget in each year, but only one per year."""
    with closing(get_db()) as conn:
        conn.execute(
            "INSERT INTO budgets (year, category, monthly_amount) VALUES (2024, 'F', 1)"
        )
        conn.execute(
            "INSERT INTO budgets (year, category, monthly_amount) VALUES (2025, 'F', 1)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO budgets (year, category, monthly_amount) "
                "VALUES (2025, 'F', 2)"
            )


def test_db_connection_closes(tmp_db_dir):
    """db_connection() yields a write connection and closes it afterwards."""
    with db_connection() as conn:
        conn.execute("SELECT 1")
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


# --- validate_year / month_filter ----------------------------------------


@pytest.mark.parametrize("value", [2000, "2025", " 2024 ", date.today().year + 1])
def test_validate_year_accepts_range(value):
    """Years from MIN_YEAR to next year are accepted (ints or numeric strings)."""
    assert validate_year(value) == int(str(value).strip())


@pytest.mark.parametrize(
    "value", [1999, 1500, date.today().year + 2, 99999999, "abc", "", None, True, "2.5"]
)
def test_validate_year_rejects(value):
    """Out-of-range or non-integer years raise ValueError."""
    with pytest.raises(ValueError):
        validate_year(value)


def test_month_filter_includes_year():
    """month_filter matches on year *and* month."""
    assert month_filter(2025, "3") == ("strftime('%Y-%m', date) = ?", "2025-03")
    assert month_filter(2025, 12, column="start_date")[0].startswith(
        "strftime('%Y-%m', start_date)"
    )
    for bad in (0, 13, "x", None):
        with pytest.raises(ValueError):
            month_filter(2025, bad)


# --- read-only access ----------------------------------------------------


def test_read_db_missing_file_is_empty_and_not_created(tmp_db_dir):
    """With no finance.db, reads return empty results and create nothing."""
    with read_db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0] == 0
        assert conn.execute("SELECT * FROM budgets").fetchall() == []
    assert list(tmp_db_dir.iterdir()) == []
    assert not database_exists()


def test_read_db_is_read_only(tmp_db_dir):
    """An existing file is opened read-only."""
    with closing(get_db()) as conn:
        conn.execute("INSERT INTO expenses (date, price_sgd) VALUES ('2024-01-01', 5)")
        conn.commit()
    with read_db() as conn:
        assert conn.execute("SELECT price_sgd FROM expenses").fetchone() == (5,)
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM expenses")


def test_read_db_migrates_behind_file(tmp_db_dir):
    """A finance.db below the head is migrated once before the read-only open."""
    get_db().close()
    with closing(sqlite3.connect(str(db_path()))) as conn:
        conn.execute("DELETE FROM schema_meta")
        conn.execute("PRAGMA user_version = 2")
        conn.commit()
    reset_init_cache()
    with read_db() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == HEAD
        assert conn.execute("SELECT value FROM schema_meta").fetchone() == ("cents",)
    with patch("setup.setup_db.get_db") as mock_get_db, read_db():
        pass
    mock_get_db.assert_not_called()  # cached as migrated


# --- one-time setup cache ---------------------------------------------------


def test_get_db_sets_up_file_once(tmp_db_dir):
    """Schema/WAL/migration setup runs on the first open only."""
    with patch(
        "setup.setup_db._create_schema", side_effect=_create_schema
    ) as mock_schema:
        get_db().close()
        get_db().close()
    assert mock_schema.call_count == 1


def test_get_db_keeps_busy_timeout_per_connection(tmp_db_dir):
    """busy_timeout is set on every connection, cached or not."""
    get_db().close()
    with closing(get_db()) as conn:
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_get_db_sets_up_again_after_file_disappears(tmp_db_dir):
    """A deleted DB file is recreated with its full schema on the next open."""
    get_db().close()
    for leftover in tmp_db_dir.glob("finance.db*"):
        leftover.unlink()
    with closing(get_db()) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    assert {"expenses", "recurring_expenses", "salary", "budgets"} <= tables
    assert version == HEAD


def test_reset_init_cache_forces_setup(tmp_db_dir):
    """reset_init_cache() makes the next open run the setup again."""
    get_db().close()
    reset_init_cache()
    with patch(
        "setup.setup_db._create_schema", side_effect=_create_schema
    ) as mock_schema:
        get_db().close()
    assert mock_schema.call_count == 1


# --- refused migrations are not cached as done -----------------------------


def _break_database():
    """Make finance.db look un-migrated with a non-numeric money value."""
    get_db().close()
    with closing(sqlite3.connect(str(db_path()))) as conn:
        conn.execute(
            "INSERT INTO salary (start_date, end_date, amount) VALUES ('2023', '', 'x')"
        )
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
    reset_init_cache()


def test_get_db_refused_migration_is_not_cached(tmp_db_dir):
    """A MigrationSafetyError propagates and the file is retried on every open."""
    _break_database()
    for _ in range(2):
        with pytest.raises(MigrationSafetyError):
            get_db()
    with closing(sqlite3.connect(str(db_path()))) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1


def test_read_db_refused_migration_is_not_cached(tmp_db_dir):
    """The read path surfaces the refusal and does not mark the file migrated."""
    _break_database()
    for _ in range(2):
        with pytest.raises(MigrationSafetyError), read_db():
            pass  # pragma: no cover - the open raises
