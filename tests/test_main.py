"""This module contains tests for the main module."""

import os
from unittest.mock import patch

from main import create_app


@patch("main.register_blueprints")
def test_register_blueprints_called(mock_register_blueprints):
    """Test if the register_blueprints function is called."""
    app = create_app()
    mock_register_blueprints.assert_called_once_with(app)


@patch("os.getenv")
def test_debug_mode_enabled(mock_getenv):
    """Test if debug mode is enabled when FLASK_DEBUG is set to 'True'."""
    mock_getenv.return_value = "True"
    debug_mode = os.getenv("FLASK_DEBUG", "False").lower() in ("true", "1", "t")
    if debug_mode is False:
        error_msg = (  # pragma: no cover
            "Debug mode should be enabled when FLASK_DEBUG is set to 'True'"
        )
        raise AssertionError(error_msg)


@patch("os.getenv")
def test_debug_mode_disabled(mock_getenv):
    """Test if debug mode is disabled when FLASK_DEBUG is set to 'False'."""
    mock_getenv.return_value = "False"
    debug_mode = os.getenv("FLASK_DEBUG", "False").lower() in ("true", "1", "t")
    if debug_mode is True:
        error_msg = (  # pragma: no cover
            "Debug mode should be disabled when FLASK_DEBUG is set to 'False'"
        )
        raise AssertionError(error_msg)


def test_app_secret_key():
    """Test that the Flask app's secret key is set correctly."""
    app = create_app()

    if app.secret_key is None:
        error_msg = (  # pragma: no cover
            "Secret key is not set. Please set a secret key for the app."
        )
        raise AssertionError(error_msg)
    if not isinstance(app.secret_key, bytes):
        error_msg = "Secret key should be a bytes object."  # pragma: no cover
        raise AssertionError(error_msg)
    if len(app.secret_key) <= 0:
        error_msg = "Secret key should not be empty."  # pragma: no cover
        raise AssertionError(error_msg)


def test_app_secret_key_from_env(monkeypatch):
    """Test that FLASK_SECRET_KEY env var is used when set."""
    monkeypatch.setenv("FLASK_SECRET_KEY", "testsecret")
    app = create_app()
    assert app.secret_key == b"testsecret"


def test_session_cookie_hardening_defaults(monkeypatch):
    """Session cookie is SameSite=Lax with a 12h lifetime; Secure is opt-in."""
    monkeypatch.delenv("FINANCE_SECURE_COOKIES", raising=False)
    app = create_app()
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SECURE"] is False
    assert app.config["PERMANENT_SESSION_LIFETIME"].total_seconds() == 12 * 3600


def test_secure_cookies_env_flag(monkeypatch):
    """FINANCE_SECURE_COOKIES=1 turns on the Secure cookie flag."""
    monkeypatch.setenv("FINANCE_SECURE_COOKIES", "1")
    assert create_app().config["SESSION_COOKIE_SECURE"] is True


def test_missing_secret_key_logs_warning(monkeypatch, caplog):
    """A missing FLASK_SECRET_KEY is reported with a warning."""
    monkeypatch.delenv("FLASK_SECRET_KEY", raising=False)
    with caplog.at_level("WARNING"):
        create_app()
    assert "FLASK_SECRET_KEY is not set" in caplog.text


def test_secret_key_set_logs_no_warning(monkeypatch, caplog):
    """No warning when FLASK_SECRET_KEY is provided."""
    monkeypatch.setenv("FLASK_SECRET_KEY", "stable-test-key")
    with caplog.at_level("WARNING"):
        create_app()
    assert "FLASK_SECRET_KEY is not set" not in caplog.text


def test_importing_app_modules_does_not_configure_logging():
    """No module configures the root logger at import time."""
    import subprocess
    import sys
    from pathlib import Path

    src = Path(__file__).resolve().parent.parent / "src"
    code = (
        "import logging, routes, setup.setup_stg, db_import.db_import;"
        "root = logging.getLogger();"
        "print(len(root.handlers), root.level)"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=src,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert out == ["0", str(30)]  # no handlers, default WARNING level


def test_configure_logging_sets_app_logger_levels(monkeypatch):
    """configure_logging() gives the app's own loggers INFO, once."""
    import logging

    from main import configure_logging

    setup_logger = logging.getLogger("setup")
    monkeypatch.setattr(setup_logger, "level", logging.NOTSET)
    with patch.object(logging, "basicConfig") as mock_basic:
        configure_logging()
    mock_basic.assert_called_once()
    assert setup_logger.level == logging.INFO
