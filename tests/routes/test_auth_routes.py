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
from setup.i18n import init_i18n

_TEST_USER = "testuser"
_TEST_PASS = "testpass"
_TEST_HASH = generate_password_hash(_TEST_PASS)


@pytest.fixture
def client_allow_remote(tmp_db_dir, monkeypatch):
    """Client for a remote-allowed app (allow_remote=True)."""
    from main import create_app
    from setup.setup_db import get_db

    monkeypatch.setattr("main.load_allow_remote", lambda: True)
    flask_app = create_app()
    flask_app.config["TESTING"] = True
    flask_app.config["WTF_CSRF_ENABLED"] = False
    with flask_app.app_context():
        get_db().close()
    with flask_app.test_client() as c:
        with flask_app.app_context():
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


@patch(
    "routes.admin_routes.get_admin_credentials", return_value=(_TEST_USER, _TEST_HASH)
)
def test_login_success(mock_creds, client):
    """Valid credentials set session and redirect to /."""
    response = client.post(
        "/login", data={"username": _TEST_USER, "password": _TEST_PASS}
    )
    assert response.status_code == 302
    assert response.location == "/"

    with client.session_transaction() as sess:
        assert sess.get("logged_in") is True


@patch(
    "routes.admin_routes.get_admin_credentials", return_value=(_TEST_USER, _TEST_HASH)
)
def test_login_failure(mock_creds, client):
    """Wrong password does not set session."""
    response = client.post(
        "/login", data={"username": _TEST_USER, "password": "wrongpass"}
    )
    assert response.status_code == 200
    assert b"Invalid username or password" in response.data

    with client.session_transaction() as sess:
        assert not sess.get("logged_in")


@patch("routes.admin_routes.get_admin_credentials", return_value=(None, None))
def test_login_unconfigured(mock_creds, client):
    """Login fails gracefully when credentials are not configured."""
    response = client.post("/login", data={"username": "any", "password": "any"})
    assert response.status_code == 200
    assert b"Invalid username or password" in response.data


@patch(
    "routes.admin_routes.get_admin_credentials", return_value=(_TEST_USER, _TEST_HASH)
)
def test_login_next_redirect(mock_creds, client):
    """next param is honoured on successful login (local paths only)."""
    response = client.post(
        "/login",
        data={"username": _TEST_USER, "password": _TEST_PASS, "next": "/upload_excel"},
    )
    assert response.status_code == 302
    assert response.location == "/upload_excel"


@patch(
    "routes.admin_routes.get_admin_credentials", return_value=(_TEST_USER, _TEST_HASH)
)
def test_login_next_redirect_blocks_external(mock_creds, client):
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


@pytest.mark.parametrize(
    "malicious_next",
    [
        "https:evil.com",
        "//evil.com",
        "/\\evil.com",
        "javascript:alert(1)",
        "/\t/evil.com",
        "evil.com",
    ],
)
@patch(
    "routes.admin_routes.get_admin_credentials", return_value=(_TEST_USER, _TEST_HASH)
)
def test_login_next_open_redirect_regressions(mock_creds, client, malicious_next):
    """Regression for #135: crafted next values never leave the site."""
    response = client.post(
        "/login",
        data={"username": _TEST_USER, "password": _TEST_PASS, "next": malicious_next},
    )
    assert response.status_code == 302
    assert response.location == "/"


@patch(
    "routes.admin_routes.get_admin_credentials", return_value=(_TEST_USER, _TEST_HASH)
)
def test_login_next_from_query_string_is_validated(mock_creds, client):
    """A malicious next in the query string is also rejected."""
    response = client.post(
        "/login?next=https:evil.com",
        data={"username": _TEST_USER, "password": _TEST_PASS},
    )
    assert response.status_code == 302
    assert response.location == "/"


def test_login_page_does_not_echo_unsafe_next(client):
    """GET /login drops an unsafe next instead of rendering it into the form."""
    response = client.get("/login?next=https:evil.com")
    assert response.status_code == 200
    assert b"evil.com" not in response.data


# ---------------------------------------------------------------------------
# Brute-force throttling, session fixation, constant-time compare (#137)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("login_url", ["/login", "/admin/login"])
@patch(
    "routes.admin_routes.get_admin_credentials", return_value=(_TEST_USER, _TEST_HASH)
)
def test_login_rate_limited_after_repeated_failures(mock_creds, client, login_url):
    """Five failures from one IP lock out further attempts with 429."""
    for _ in range(5):
        response = client.post(
            login_url, data={"username": _TEST_USER, "password": "wrong"}
        )
        assert response.status_code == 200
    # Even the correct password is refused while locked out.
    response = client.post(
        login_url, data={"username": _TEST_USER, "password": _TEST_PASS}
    )
    assert response.status_code == 429
    assert b"Too many failed login attempts" in response.data
    with client.session_transaction() as sess:
        assert not sess.get("logged_in")


@patch(
    "routes.admin_routes.get_admin_credentials", return_value=(_TEST_USER, _TEST_HASH)
)
def test_login_limiter_shared_between_login_views(mock_creds, client):
    """Failures on /login and /admin/login count against the same budget."""
    for url in ["/login", "/admin/login", "/login", "/admin/login", "/login"]:
        client.post(url, data={"username": _TEST_USER, "password": "wrong"})
    response = client.post(
        "/admin/login", data={"username": _TEST_USER, "password": _TEST_PASS}
    )
    assert response.status_code == 429


@patch(
    "routes.admin_routes.get_admin_credentials", return_value=(_TEST_USER, _TEST_HASH)
)
def test_login_success_resets_failure_count(mock_creds, client):
    """A successful login clears earlier failures for that IP."""
    for _ in range(4):
        client.post("/login", data={"username": _TEST_USER, "password": "wrong"})
    response = client.post(
        "/login", data={"username": _TEST_USER, "password": _TEST_PASS}
    )
    assert response.status_code == 302
    for _ in range(4):
        response = client.post(
            "/login", data={"username": _TEST_USER, "password": "wrong"}
        )
        assert response.status_code == 200


@patch(
    "routes.admin_routes.get_admin_credentials", return_value=(_TEST_USER, _TEST_HASH)
)
def test_login_rate_limit_is_per_ip(mock_creds, client):
    """A locked-out IP does not block other clients."""
    for _ in range(5):
        client.post("/login", data={"username": _TEST_USER, "password": "wrong"})
    response = client.post(
        "/login",
        data={"username": _TEST_USER, "password": _TEST_PASS},
        environ_overrides={"REMOTE_ADDR": "::1"},
    )
    assert response.status_code == 302


@pytest.mark.parametrize("login_url", ["/login", "/admin/login"])
@patch(
    "routes.admin_routes.get_admin_credentials", return_value=(_TEST_USER, _TEST_HASH)
)
def test_login_clears_preexisting_session(mock_creds, client, login_url):
    """Login starts a fresh, permanent session (no fixation of planted keys)."""
    with client.session_transaction() as sess:
        sess["planted"] = "attacker-value"
    response = client.post(
        login_url, data={"username": _TEST_USER, "password": _TEST_PASS}
    )
    assert response.status_code == 302
    with client.session_transaction() as sess:
        assert "planted" not in sess
        assert sess.get("logged_in") is True
        assert sess.permanent is True
    cookie = response.headers.get("Set-Cookie", "")
    assert "SameSite=Lax" in cookie
    assert "Expires=" in cookie


@patch(
    "routes.admin_routes.get_admin_credentials", return_value=(_TEST_USER, _TEST_HASH)
)
def test_login_non_ascii_username_rejected_cleanly(mock_creds, client):
    """compare_digest on bytes: a non-ASCII username fails without a 500."""
    response = client.post(
        "/login", data={"username": "us\u00e9r", "password": _TEST_PASS}
    )
    assert response.status_code == 200
    assert b"Invalid username or password" in response.data


# ---------------------------------------------------------------------------
# Logout
# ---------------------------------------------------------------------------


def test_logout_clears_session(logged_in_client):
    """Logout clears both logged_in and admin_logged_in."""
    with logged_in_client.session_transaction() as sess:
        sess["admin_logged_in"] = True

    response = logged_in_client.get("/logout")
    assert response.status_code == 302

    with logged_in_client.session_transaction() as sess:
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


@patch(
    "routes.admin_routes.get_admin_credentials", return_value=(_TEST_USER, _TEST_HASH)
)
def test_admin_login_grants_app_session(mock_creds, client):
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
    CSRFProtect(app)
    init_i18n(app)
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


# ---------------------------------------------------------------------------
# Separate everyday app user (app_username / app_password_hash)
# ---------------------------------------------------------------------------

_APP_USER = "everyday"
_APP_PASS = "app-pass"
_APP_HASH = generate_password_hash(_APP_PASS)


def _with_users(admin=(_TEST_USER, _TEST_HASH), app=(_APP_USER, _APP_HASH)):
    return (
        patch("routes.admin_routes.get_admin_credentials", return_value=admin),
        patch("routes.admin_routes.get_app_credentials", return_value=app),
    )


def test_app_user_logs_in_to_the_app_only(client):
    """The app user gets the app session but not the admin one."""
    admin, app = _with_users()
    with admin, app:
        response = client.post(
            "/login", data={"username": _APP_USER, "password": _APP_PASS}
        )
    assert response.status_code == 302
    with client.session_transaction() as sess:
        assert sess.get("logged_in") is True
        assert not sess.get("admin_logged_in")


def test_app_user_cannot_open_the_admin_panel(client):
    admin, app = _with_users()
    with admin, app:
        response = client.post(
            "/admin/login", data={"username": _APP_USER, "password": _APP_PASS}
        )
    assert response.status_code == 200
    assert b"Invalid username or password" in response.data
    with client.session_transaction() as sess:
        assert not sess.get("admin_logged_in")
        assert not sess.get("logged_in")


def test_admin_still_logs_in_to_the_app(client):
    admin, app = _with_users()
    with admin, app:
        response = client.post(
            "/login", data={"username": _TEST_USER, "password": _TEST_PASS}
        )
    assert response.status_code == 302


@pytest.mark.parametrize(
    ("username", "password"),
    [(_APP_USER, _TEST_PASS), (_TEST_USER, _APP_PASS), (_APP_USER, "nope")],
)
def test_app_login_does_not_mix_users(client, username, password):
    """One user's name with the other's password is refused."""
    admin, app = _with_users()
    with admin, app:
        response = client.post(
            "/login", data={"username": username, "password": password}
        )
    assert response.status_code == 200
    with client.session_transaction() as sess:
        assert not sess.get("logged_in")


def test_app_user_works_without_admin_credentials(client):
    admin, app = _with_users(admin=(None, None))
    with admin, app:
        response = client.post(
            "/login", data={"username": _APP_USER, "password": _APP_PASS}
        )
    assert response.status_code == 302


# ---------------------------------------------------------------------------
# Session cookie name and the friendly CSRF error page
# ---------------------------------------------------------------------------


@pytest.fixture
def csrf_app(app):
    """The full app with CSRF protection switched back on."""
    app.config["WTF_CSRF_ENABLED"] = True
    return app


def test_session_cookie_has_its_own_name(client):
    """Not Flask's default "session", which other apps on the host may share."""
    client.get("/login")
    assert client.get_cookie("finance_session") is not None
    assert client.get_cookie("session") is None


def test_login_without_session_cookie_explains_what_to_do(csrf_app):
    with csrf_app.test_client() as c:
        response = c.post("/login", data={"username": "u", "password": "p"})
    assert response.status_code == 400
    page = response.get_data(as_text=True)
    assert "That didn&#39;t go through" in page or "That didn't go through" in page
    assert "Reload the page and try again" in page
    assert "FINANCE_SECURE_COOKIES is on" not in page


def test_secure_cookies_over_http_names_the_setting(csrf_app):
    csrf_app.config["SESSION_COOKIE_SECURE"] = True
    with csrf_app.test_client() as c:
        response = c.post("/login", data={"username": "u", "password": "p"})
    assert response.status_code == 400
    assert "FINANCE_SECURE_COOKIES is on" in response.get_data(as_text=True)


def test_secure_cookies_over_https_get_the_generic_message(csrf_app):
    csrf_app.config["SESSION_COOKIE_SECURE"] = True
    with csrf_app.test_client() as c:
        response = c.post(
            "/login",
            data={"username": "u", "password": "p"},
            base_url="https://localhost",
        )
    assert response.status_code == 400
    assert "FINANCE_SECURE_COOKIES is on" not in response.get_data(as_text=True)


def test_json_request_gets_json_error(csrf_app):
    with csrf_app.test_client() as c:
        with c.session_transaction() as sess:
            sess["logged_in"] = True
        response = c.post(
            "/expense/1/delete", json={"year": 2025}, headers={"X-CSRFToken": "bad"}
        )
    assert response.status_code == 400
    body = response.get_json()
    assert body["success"] is False and "Reload the page" in body["error"]
