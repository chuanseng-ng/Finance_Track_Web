"""Tests for app-wide auth: login gate, localhost guard, and CSRF integration."""

from unittest.mock import patch
import pytest
from flask import Flask
from flask_wtf import CSRFProtect
from werkzeug.security import generate_password_hash
from routes import register_blueprints
from routes.admin_routes import admin_bp
from routes.auth_routes import auth_bp
from setup.auth import make_localhost_guard, require_login

_TEST_USER = "testuser"
_TEST_PASS = "testpass"
_TEST_HASH = generate_password_hash(_TEST_PASS)


def _make_app(allow_remote=False):
    """Build a minimal app with both security layers (CSRF disabled for most tests)."""
    app = Flask(__name__, template_folder="../../src/templates")
    app.secret_key = "test_secret"
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False
    CSRFProtect(app)
    register_blueprints(app)
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(auth_bp)
    app.before_request(make_localhost_guard(allow_remote))
    app.before_request(require_login)
    return app


@pytest.fixture
def client():
    app = _make_app(allow_remote=False)
    with app.test_client() as c:
        with app.app_context():
            yield c


@pytest.fixture
def client_allow_remote():
    app = _make_app(allow_remote=True)
    with app.test_client() as c:
        with app.app_context():
            yield c


# ---------------------------------------------------------------------------
# Login gate
# ---------------------------------------------------------------------------


def test_login_page_renders(client):
    """GET /login is accessible without authentication."""
    response = client.get("/login")
    assert response.status_code == 200
    assert b"Login" in response.data


def test_unauthenticated_index_redirects_to_login(client):
    """GET / redirects to /login when not authenticated."""
    response = client.get("/")
    assert response.status_code == 302
    assert "/login" in response.location


def test_admin_login_accessible_unauthenticated(client):
    """GET /admin/login is reachable without app login."""
    response = client.get("/admin/login")
    assert response.status_code == 200


@patch("routes.admin_routes.ADMIN_USERNAME", _TEST_USER)
@patch("routes.admin_routes.ADMIN_PASSWORD_HASH", _TEST_HASH)
def test_login_success(client):
    """Valid credentials set session and redirect to /."""
    response = client.post(
        "/login", data={"username": _TEST_USER, "password": _TEST_PASS}
    )
    assert response.status_code == 302
    assert response.location == "/"

    with client.session_transaction() as sess:
        assert sess.get("logged_in") is True


@patch("routes.admin_routes.ADMIN_USERNAME", _TEST_USER)
@patch("routes.admin_routes.ADMIN_PASSWORD_HASH", _TEST_HASH)
def test_login_failure(client):
    """Wrong password does not set session."""
    response = client.post(
        "/login", data={"username": _TEST_USER, "password": "wrongpass"}
    )
    assert response.status_code == 200
    assert b"Invalid username or password" in response.data

    with client.session_transaction() as sess:
        assert not sess.get("logged_in")


@patch("routes.admin_routes.ADMIN_USERNAME", None)
@patch("routes.admin_routes.ADMIN_PASSWORD_HASH", None)
def test_login_unconfigured(client):
    """Login fails gracefully when credentials are not configured."""
    response = client.post("/login", data={"username": "any", "password": "any"})
    assert response.status_code == 200
    assert b"Invalid username or password" in response.data


@patch("routes.admin_routes.ADMIN_USERNAME", _TEST_USER)
@patch("routes.admin_routes.ADMIN_PASSWORD_HASH", _TEST_HASH)
def test_login_next_redirect(client):
    """next param is honoured on successful login (local paths only)."""
    response = client.post(
        "/login",
        data={"username": _TEST_USER, "password": _TEST_PASS, "next": "/upload_excel"},
    )
    assert response.status_code == 302
    assert response.location == "/upload_excel"


@patch("routes.admin_routes.ADMIN_USERNAME", _TEST_USER)
@patch("routes.admin_routes.ADMIN_PASSWORD_HASH", _TEST_HASH)
def test_login_next_redirect_blocks_external(client):
    """External URLs in next are ignored; falls back to /."""
    response = client.post(
        "/login",
        data={
            "username": _TEST_USER,
            "password": _TEST_PASS,
            "next": "http://evil.example.com/steal",
        },
    )
    assert response.status_code == 302
    assert response.location == "/"


# ---------------------------------------------------------------------------
# Logout
# ---------------------------------------------------------------------------


def test_logout_clears_session(client):
    """Logout clears both logged_in and admin_logged_in."""
    with client.session_transaction() as sess:
        sess["logged_in"] = True
        sess["admin_logged_in"] = True

    response = client.get("/logout")
    assert response.status_code == 302

    with client.session_transaction() as sess:
        assert not sess.get("logged_in")
        assert not sess.get("admin_logged_in")


# ---------------------------------------------------------------------------
# Localhost guard
# ---------------------------------------------------------------------------


def test_non_localhost_blocked(client):
    """Non-localhost requests are 403 when allow_remote=False."""
    response = client.get("/login", environ_base={"REMOTE_ADDR": "192.168.1.100"})
    assert response.status_code == 403


def test_localhost_allowed(client):
    """Localhost requests pass through the guard."""
    response = client.get("/login", environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert response.status_code == 200


def test_ipv6_localhost_allowed(client):
    """IPv6 loopback passes the guard."""
    response = client.get("/login", environ_base={"REMOTE_ADDR": "::1"})
    assert response.status_code == 200


def test_non_localhost_allowed_when_remote_enabled(client_allow_remote):
    """Non-localhost requests pass when allow_remote=True."""
    response = client_allow_remote.get(
        "/login", environ_base={"REMOTE_ADDR": "192.168.1.100"}
    )
    assert response.status_code == 200


# ---------------------------------------------------------------------------
# Admin login also grants app access
# ---------------------------------------------------------------------------


@patch("routes.admin_routes.ADMIN_USERNAME", _TEST_USER)
@patch("routes.admin_routes.ADMIN_PASSWORD_HASH", _TEST_HASH)
def test_admin_login_grants_app_session(client):
    """Successful admin login sets session[logged_in] so no double-login needed."""
    with patch("routes.admin_routes.check_password_hash", return_value=True):
        client.post(
            "/admin/login", data={"username": _TEST_USER, "password": _TEST_PASS}
        )

    with client.session_transaction() as sess:
        assert sess.get("logged_in") is True
        assert sess.get("admin_logged_in") is True


# ---------------------------------------------------------------------------
# CSRF enforcement (re-enable CSRF for this section)
# ---------------------------------------------------------------------------


def _make_csrf_app():
    app = Flask(__name__, template_folder="../../src/templates")
    app.secret_key = "test_csrf_secret"
    app.config["TESTING"] = True
    # CSRF enabled
    CSRFProtect(app)
    register_blueprints(app)
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(auth_bp)
    app.before_request(make_localhost_guard(False))
    app.before_request(require_login)
    return app


def test_csrf_blocks_post_without_token():
    """POST without a CSRF token is rejected 400 when CSRF is enabled."""
    app = _make_csrf_app()
    with app.test_client() as c:
        with app.app_context():
            with c.session_transaction() as sess:
                sess["logged_in"] = True
            response = c.post(
                "/add_expense",
                json={
                    "date": "2025-01-01",
                    "category": "Food",
                    "item": "Lunch",
                    "location": "Cafe",
                    "price": 10.0,
                    "currency": "SGD",
                },
                headers={"Content-Type": "application/json"},
            )
    assert response.status_code == 400
