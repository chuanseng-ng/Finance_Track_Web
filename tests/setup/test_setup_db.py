"""This module contains tests for the setup_db module."""

from contextlib import closing
from unittest.mock import MagicMock, call, patch

from setup.setup_db import _db_dir, get_db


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
