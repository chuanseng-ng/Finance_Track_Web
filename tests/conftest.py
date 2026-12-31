"""Shared pytest configuration: put src/ on sys.path and provide shared fixtures."""

import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

# Importing main runs create_app() at module level, which opens (and would
# merge legacy files in) the data directory. Point it at a throwaway directory
# so the test session never touches a developer's real data/ folder.
os.environ.setdefault("FINANCE_DB_DIR", tempfile.mkdtemp(prefix="finance-tests-"))


@pytest.fixture
def tmp_db_dir(tmp_path, monkeypatch):
    """Set FINANCE_DB_DIR to a temp directory so DB files are isolated per test."""
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def app(tmp_db_dir):
    """Full Flask app using create_app(), wired to a temp SQLite directory."""
    from main import create_app
    from setup.setup_db import get_db

    flask_app = create_app()
    flask_app.config["TESTING"] = True
    flask_app.config["WTF_CSRF_ENABLED"] = False

    with flask_app.app_context():
        get_db().close()

    yield flask_app


@pytest.fixture
def client(app):
    """Unauthenticated test client."""
    return app.test_client()


@pytest.fixture
def logged_in_client(client):
    """Test client with session[logged_in] = True."""
    with client.session_transaction() as sess:
        sess["logged_in"] = True
    return client


@pytest.fixture
def admin_client(client):
    """Test client with session[logged_in] and session[admin_logged_in] = True."""
    with client.session_transaction() as sess:
        sess["logged_in"] = True
        sess["admin_logged_in"] = True
    return client


@pytest.fixture(autouse=True)
def system_clock(monkeypatch):
    """Make the app's "now" the machine's local time, as the tests' own
    ``date.today()`` is. The app measures "today" in the user's time zone
    (``setup/clock.py``, default Asia/Singapore), which differs from a UTC test
    machine for hours a day. ``tests/setup/test_clock.py`` overrides this
    fixture to test the real clock.
    """
    from datetime import datetime

    from setup import clock

    monkeypatch.setattr(clock, "now", lambda: datetime.now())
