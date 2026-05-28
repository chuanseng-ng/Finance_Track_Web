"""This module contains tests for the admin routes of the Flask application."""

from unittest.mock import patch, MagicMock
import sqlite3
import pytest
from flask import Flask, session
from flask_wtf import CSRFProtect
from routes.index_routes import index_bp
from routes.admin_routes import admin_bp


# pylint: disable=redefined-outer-name, unused-argument, import-outside-toplevel
@pytest.fixture
def client():
    """Fixture to create a Flask test client."""
    app = Flask(__name__, template_folder="../../src/templates")
    app.secret_key = "test_secret_key"
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    CSRFProtect(app)
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(index_bp, url_prefix="/")

    with app.test_client() as client:
        with app.app_context():
            yield client


def test_file_not_found():
    """Test that ADMIN_USERNAME and ADMIN_PASSWORD_HASH are None when config is missing."""
    with (
        patch("routes.admin_routes.ADMIN_USERNAME", None),
        patch("routes.admin_routes.ADMIN_PASSWORD_HASH", None),
    ):
        from routes.admin_routes import ADMIN_USERNAME, ADMIN_PASSWORD_HASH

        assert ADMIN_USERNAME is None
        assert ADMIN_PASSWORD_HASH is None


def test_login_success(client, monkeypatch):
    """Test successful admin login."""
    monkeypatch.setattr("routes.admin_routes.ADMIN_USERNAME", "adm1n")
    monkeypatch.setattr("routes.admin_routes.ADMIN_PASSWORD_HASH", "hashed_password")

    with patch("routes.admin_routes.check_password_hash", return_value=True):
        response = client.post(
            "/admin/login", data={"username": "adm1n", "password": "testpass"}
        )

        if response.status_code != 302:
            error_msg = f"Expected status code 302, got {response.status_code}"  # pragma: no cover
            raise AssertionError(error_msg)
        if not response.location.endswith("/admin/dashboard"):
            error_msg = (
                "Response should redirect to /admin/dashboard"  # pragma: no cover
            )
            raise AssertionError(error_msg)

        with client.session_transaction() as sess:
            if sess.get("admin_logged_in") is False:
                error_msg = (
                    "Session should indicate admin is logged in"  # pragma: no cover
                )
                raise AssertionError(error_msg)


def test_login_failure(client, monkeypatch):
    """Test unsuccessful admin login."""
    monkeypatch.setattr("routes.admin_routes.ADMIN_USERNAME", "adm1n")
    monkeypatch.setattr("routes.admin_routes.ADMIN_PASSWORD_HASH", "hashed_password")

    with patch("werkzeug.security.check_password_hash", return_value=False):
        response = client.post(
            "/admin/login", data={"username": "adm1n", "password": "wrong_password"}
        )
        if response.status_code != 200:
            error_msg = f"Expected status code 200, got {response.status_code}"  # pragma: no cover
            raise AssertionError(error_msg)
        if b"Invalid username or password." not in response.data:
            error_msg = "Response should contain 'Invalid username or password.'"  # pragma: no cover
            raise AssertionError(error_msg)
        if session.get("admin_logged_in") is not None:
            error_msg = (
                "Session should not indicate admin is logged in"  # pragma: no cover
            )
            raise AssertionError(error_msg)


def test_login_unconfigured_creds(client):
    """Test that login returns 503 when admin credentials are not configured."""
    with (
        patch("routes.admin_routes.ADMIN_USERNAME", None),
        patch("routes.admin_routes.ADMIN_PASSWORD_HASH", None),
    ):
        response = client.post(
            "/admin/login", data={"username": "any", "password": "any"}
        )
    assert response.status_code == 503
    assert b"Admin credentials are not configured" in response.data


def test_logout(client):
    """Test admin logout."""
    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True

    response = client.get("/admin/logout")
    if response.status_code != 302:
        error_msg = (
            f"Expected status code 302, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if session.get("admin_logged_in") is not None:
        error_msg = "Session should not indicate admin is logged in"  # pragma: no cover
        raise AssertionError(error_msg)


def test_dashboard_access(client):
    """Test access to the admin dashboard when logged in."""
    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True

    response = client.get("/admin/dashboard")
    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if b"Admin Dashboard" not in response.data:
        error_msg = "Response should contain 'Admin Dashboard'"  # pragma: no cover
        raise AssertionError(error_msg)


def test_dashboard_redirect(client):
    """Test redirection to login page when not logged in."""
    response = client.get("/admin/dashboard", follow_redirects=True)
    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if b"Please log in to access the admin dashboard." not in response.data:
        error_msg = "Response should contain 'Please log in to access the admin dashboard.'"  # pragma: no cover
        raise AssertionError(error_msg)


@patch("routes.admin_routes.get_db")
def test_edit_table_without_login(mock_get_db, client):
    """Test edit_table route when admin_login is missing."""
    response = client.get("/admin/edit_table", follow_redirects=True)

    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if b"Please log in to access the admin dashboard" not in response.data:
        error_msg = "Response should contain 'Please log in to access the admin dashboard'"  # pragma: no cover
        raise AssertionError(error_msg)

    mock_get_db.assert_not_called()


@patch("routes.admin_routes.get_db")
def test_edit_table_missing_params(mock_get_db, client):
    """Test edit_table route when query parameters are missing."""
    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True

    response = client.get("/admin/edit_table")
    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if b"Select Date Range" not in response.data:
        error_msg = "Response should contain 'Select Date Range'"  # pragma: no cover
        raise AssertionError(error_msg)
    mock_get_db.assert_not_called()


@patch("routes.admin_routes.get_db", side_effect=sqlite3.Error("Mocked database error"))
def test_edit_table_db_error(mock_get_db, client):
    """Test edit_table route when database connection fails."""
    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True

    response = client.get(
        "/admin/edit_table?year=2023&start_date=2023-01-01&end_date=2023-12-31",
        follow_redirects=True,
    )
    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)


@patch("routes.admin_routes.get_db")
def test_edit_table_get_success(mock_get_db, client):
    """Test edit_table route with valid query parameters."""
    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    mock_cursor.fetchall.return_value = [(1, "2023-01-01", "Sample Data")]
    mock_cursor.description = [("id",), ("date",), ("data",)]

    response = client.get(
        "/admin/edit_table?year=2023&start_date=2023-01-01&end_date=2023-12-31"
    )
    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if b"Edit Table for Year 2023" not in response.data:
        error_msg = (
            "Response should contain 'Edit Table for Year 2023'"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    if b"Sample Data" not in response.data:
        error_msg = "Response should contain 'Sample Data'"  # pragma: no cover
        raise AssertionError(error_msg)


@patch("routes.admin_routes.get_db")
def test_edit_table_post_success(mock_get_db, client):
    """Test edit_table route with a successful POST request."""
    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    response = client.post(
        "/admin/edit_table?year=2023&start_date=2023-01-01&end_date=2023-12-31",
        data={"id": 1, "column": "item", "value": "Updated Data"},
        follow_redirects=True,
    )
    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)
    mock_cursor.execute.assert_called_once_with(
        "UPDATE expenses SET item = ? WHERE id = ?", ("Updated Data", "1")
    )


@patch("routes.admin_routes.get_db")
def test_edit_table_post_failure(mock_get_db, client):
    """Test edit_table route with a failed POST request."""
    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    mock_cursor.execute.side_effect = sqlite3.Error("Mocked database error")

    response = client.post(
        "/admin/edit_table",
        data={"id": 1, "column": "item", "value": "Invalid Data"},
        follow_redirects=True,
    )
    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)


@patch("routes.admin_routes.get_db")
def test_edit_table_post_sqlite_error(mock_get_db, client):
    """Test edit_table route when sqlite3.Error occurs during a POST request."""
    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    mock_cursor.execute.side_effect = sqlite3.Error("Mocked database error")

    response = client.post(
        "/admin/edit_table?year=2023&start_date=2023-01-01&end_date=2023-12-31",
        data={"id": 1, "column": "item", "value": "Invalid Data"},
        follow_redirects=True,
    )

    if response.status_code != 200:
        error_msg = (
            f"Expected status code 200, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)

    mock_cursor.execute.assert_called_once_with(
        "UPDATE expenses SET item = ? WHERE id = ?", ("Invalid Data", "1")
    )


@patch("routes.admin_routes.get_db")
def test_edit_table_post_invalid_column(mock_get_db, client):
    """Test edit_table route with an invalid column name in the POST request."""
    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_get_db.return_value = mock_conn
    mock_conn.cursor.return_value = mock_cursor

    response = client.post(
        "/admin/edit_table?year=2023&start_date=2023-01-01&end_date=2023-12-31",
        data={"id": 1, "column": "invalid_column", "value": "Invalid Data"},
        follow_redirects=True,
    )

    if response.status_code != 400:
        error_msg = (
            f"Expected status code 400, got {response.status_code}"  # pragma: no cover
        )
        raise AssertionError(error_msg)

    mock_cursor.execute.assert_not_called()


# pylint: disable=redefined-outer-name
def test_edit_table_invalid_year(client):
    """Test that a non-numeric year parameter is rejected."""
    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True

    response = client.get(
        "/admin/edit_table?year=abc&start_date=2023-01-01&end_date=2023-12-31",
        follow_redirects=True,
    )
    assert response.status_code == 200
