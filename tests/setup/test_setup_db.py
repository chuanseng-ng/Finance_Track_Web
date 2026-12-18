"""This module contains tests for the setup_db module."""

import sqlite3
from contextlib import closing
from datetime import date
from unittest.mock import MagicMock, call, patch

import pytest

from setup.migrations import MIGRATIONS
from setup.setup_db import (
    _create_schema,
    _db_dir,
    db_exists,
    get_db,
    month_filter,
    query_multi_year,
    read_db,
    validate_year,
)


def test_db_dir_uses_env(monkeypatch, tmp_path):
    """Test that FINANCE_DB_DIR env var controls the DB directory."""
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    result = _db_dir()
    assert result == tmp_path


def test_db_dir_default_is_data_folder(monkeypatch):
    """Test that the default DB dir resolves to <repo-root>/data."""
    monkeypatch.delenv("FINANCE_DB_DIR", raising=False)
    result = _db_dir()
    assert result.name == "data"
    assert result.exists()


def test_get_db_creates_tables(monkeypatch, tmp_path):
    """Test if get_db creates the required tables."""
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    with (
        patch("setup.setup_db.sqlite3.connect") as mock_connect,
        patch("setup.setup_db.apply_migrations") as _mock_migrate,
    ):
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_connect.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor

        year = 2023
        conn = get_db(year)

        expected_db_path = str(tmp_path / f"expenses_{year}.db")
        mock_connect.assert_called_once_with(expected_db_path)

        expected_calls = [
            call(
                """CREATE TABLE IF NOT EXISTS expenses (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        date TEXT,
                        category TEXT,
                        item TEXT,
                        location TEXT,
                        price REAL,
                        currency TEXT,
                        price_sgd REAL)"""
            ),
            call(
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
            ),
            call(
                """CREATE TABLE IF NOT EXISTS salary (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        start_date TEXT,
                        end_date TEXT,
                        amount REAL)"""
            ),
        ]
        mock_cursor.execute.assert_has_calls(expected_calls, any_order=True)

        mock_conn.commit.assert_called_once()

        if conn != mock_conn:
            error_msg = (
                "get_db should return the connection object."  # pragma: no cover
            )
            raise AssertionError(error_msg)


def test_get_db_creates_budget_alert_log(monkeypatch, tmp_path):
    """get_db creates the budget_alert_log dedupe table in a real DB file."""
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    with closing(get_db(2024)) as conn:
        row = conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'budget_alert_log'"
        ).fetchone()
        assert row is not None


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


def test_read_db_missing_file_is_empty_and_not_created(monkeypatch, tmp_path):
    """Reading a year with no DB file returns empty results and creates nothing."""
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    with read_db(2019) as conn:
        assert conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0] == 0
        assert conn.execute("SELECT * FROM budgets").fetchall() == []
    assert list(tmp_path.iterdir()) == []
    assert not db_exists(2019)


def test_read_db_is_read_only(monkeypatch, tmp_path):
    """An existing file is opened read-only."""
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    with closing(get_db(2024)) as conn:
        conn.execute("INSERT INTO expenses (date, price_sgd) VALUES ('2024-01-01', 5)")
        conn.commit()
    with read_db(2024) as conn:
        assert conn.execute("SELECT price_sgd FROM expenses").fetchone() == (5,)
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM expenses")


def test_read_db_migrates_legacy_file(monkeypatch, tmp_path):
    """A legacy (user_version 0) file is migrated before the read-only open."""
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    with closing(sqlite3.connect(str(tmp_path / "expenses_2023.db"))) as conn:
        _create_schema(conn)  # pre-migration schema, user_version 0
        conn.execute(
            "INSERT INTO expenses (date, price_sgd) VALUES ('2023-01-01', 1.5)"
        )
        conn.commit()
    with read_db(2023) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        price = conn.execute("SELECT price_sgd FROM expenses").fetchone()[0]
    assert version == MIGRATIONS[-1][0]
    assert price == 150  # legacy REAL dollars were converted to cents


def test_query_multi_year_handles_more_than_ten_files(monkeypatch, tmp_path):
    """15 year files exceed SQLite's 10-ATTACH limit; batching still reads all."""
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    years = list(range(2010, 2025))
    for year in years:
        with closing(get_db(year)) as conn:
            conn.execute(
                "INSERT INTO salary (start_date, end_date, amount) VALUES (?, '', ?)",
                (f"{year}-01-01", year),
            )
            conn.commit()
    rows = query_multi_year(
        years + [2026],  # 2026 has no file: skipped, not created
        lambda _y, schema: (f"SELECT amount FROM {schema}.salary", ()),
    )
    assert sorted(r[0] for r in rows) == years
    assert not db_exists(2026)
    assert query_multi_year([], lambda _y, s: ("", ())) == []


# --- one-time per-file setup cache ----------------------------------------


def test_get_db_sets_up_each_file_once(monkeypatch, tmp_path):
    """Schema/WAL/migration setup runs on the first open of a file only."""
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    with patch(
        "setup.setup_db._create_schema", side_effect=_create_schema
    ) as mock_schema:
        get_db(2021).close()
        get_db(2021).close()
        assert mock_schema.call_count == 1
        get_db(2022).close()  # a different file is set up on its own
        assert mock_schema.call_count == 2


def test_get_db_keeps_busy_timeout_per_connection(monkeypatch, tmp_path):
    """busy_timeout is set on every connection, cached or not."""
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    get_db(2021).close()
    with closing(get_db(2021)) as conn:
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_get_db_sets_up_again_after_file_disappears(monkeypatch, tmp_path):
    """A deleted DB file is recreated with its full schema on the next open."""
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    get_db(2021).close()
    for leftover in tmp_path.glob("expenses_2021.db*"):
        leftover.unlink()
    with closing(get_db(2021)) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    assert {"expenses", "recurring_expenses", "salary", "budgets"} <= tables
    assert version == MIGRATIONS[-1][0]


def test_reset_init_cache_forces_setup(monkeypatch, tmp_path):
    """reset_init_cache() makes the next open run the setup again."""
    from setup.setup_db import reset_init_cache

    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    get_db(2021).close()
    reset_init_cache()
    with patch(
        "setup.setup_db._create_schema", side_effect=_create_schema
    ) as mock_schema:
        get_db(2021).close()
    assert mock_schema.call_count == 1


# --- refused migrations are not cached as done -----------------------------


def _write_unmigratable_file(path):
    with closing(sqlite3.connect(str(path))) as conn:
        _create_schema(conn)
        conn.execute(
            "INSERT INTO salary (start_date, amount) VALUES ('2023-01-01', 'x')"
        )
        conn.commit()


def test_get_db_refused_migration_is_not_cached(monkeypatch, tmp_path):
    """A MigrationSafetyError propagates and the file is retried on every open."""
    from setup.migrations import MigrationSafetyError
    from setup.setup_db import _INITIALISED

    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    _write_unmigratable_file(tmp_path / "expenses_2023.db")
    for _ in range(2):
        with pytest.raises(MigrationSafetyError):
            get_db(2023)
    assert str((tmp_path / "expenses_2023.db").resolve()) not in _INITIALISED
    with closing(sqlite3.connect(str(tmp_path / "expenses_2023.db"))) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0


def test_read_db_refused_migration_is_not_cached(monkeypatch, tmp_path):
    """The read path surfaces the refusal and does not mark the file migrated."""
    from setup.migrations import MigrationSafetyError
    from setup.setup_db import _MIGRATED

    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    _write_unmigratable_file(tmp_path / "expenses_2023.db")
    for _ in range(2):
        with pytest.raises(MigrationSafetyError), read_db(2023):
            pass  # pragma: no cover - the open raises
    assert str((tmp_path / "expenses_2023.db").resolve()) not in _MIGRATED
