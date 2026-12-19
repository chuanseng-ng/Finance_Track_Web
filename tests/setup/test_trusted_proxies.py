"""Tests for the trusted reverse-proxy setting (FINANCE_TRUSTED_PROXIES)."""

import logging
from unittest.mock import patch

import pytest
from flask import request
from werkzeug.security import generate_password_hash

import setup.config as config
from setup.auth import load_trusted_proxies

_USER = "proxyuser"
_PASS = "proxypass"
_HASH = generate_password_hash(_PASS)

# A reverse proxy on the Docker bridge and two internet clients
# (documentation address ranges).
_PROXY = "172.17.0.1"
_CLIENT_A = "203.0.113.9"
_CLIENT_B = "198.51.100.7"


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    """No ambient env var; reset the once-only warning and rejection log."""
    monkeypatch.delenv(config.ENV_TRUSTED_PROXIES, raising=False)
    config._FORWARDED_WARNING_LOGGED[0] = False
    config._LOGGED_REJECTIONS.clear()
    yield
    config._FORWARDED_WARNING_LOGGED[0] = False
    config._LOGGED_REJECTIONS.clear()


@pytest.fixture
def cfg_file(tmp_path, monkeypatch):
    """Point the auth config reader at a temp YAML file; return a writer."""
    path = tmp_path / "user_config.yaml"
    monkeypatch.setattr("setup.auth._CONFIG_PATH", str(path))

    def write(text: str) -> None:
        path.write_text(text, encoding="utf-8")

    return write


def _make_app(monkeypatch, *, trusted: int, allow_remote: bool):
    from main import create_app
    from setup.setup_db import get_db

    monkeypatch.setattr("main.load_trusted_proxies", lambda: trusted)
    monkeypatch.setattr("main.load_allow_remote", lambda: allow_remote)
    flask_app = create_app()
    flask_app.config["TESTING"] = True
    flask_app.config["WTF_CSRF_ENABLED"] = False
    with flask_app.app_context():
        get_db().close()
    return flask_app


def _via_proxy(forwarded_for: str, **headers: str) -> dict:
    """Request kwargs for a request relayed by the proxy."""
    return {
        "environ_base": {"REMOTE_ADDR": _PROXY},
        "headers": {"X-Forwarded-For": forwarded_for, **headers},
    }


# ---------------------------------------------------------------------------
# Parsing and loading
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"), [(None, 0), ("", 0), ("0", 0), ("1", 1), (" 2 ", 2), (5, 5)]
)
def test_parse_trusted_proxies_valid(raw, expected):
    """Whole numbers 0-5 are accepted; unset means no proxy."""
    assert config.parse_trusted_proxies(raw, "x") == expected


@pytest.mark.parametrize("raw", ["one", "-1", "6", "1.5", True])
def test_parse_trusted_proxies_invalid_is_zero_with_warning(raw, caplog):
    """Anything else falls back to 0 (the safe default) and is logged."""
    with caplog.at_level(logging.WARNING):
        assert config.parse_trusted_proxies(raw, "trusted_proxies") == 0
    assert "trusted_proxies" in caplog.text


def test_load_trusted_proxies_env_wins_over_yaml(cfg_file, monkeypatch):
    """FINANCE_TRUSTED_PROXIES overrides trusted_proxies in the YAML."""
    cfg_file("trusted_proxies: 1\n")
    assert load_trusted_proxies() == 1
    monkeypatch.setenv(config.ENV_TRUSTED_PROXIES, "0")
    assert load_trusted_proxies() == 0
    monkeypatch.setenv(config.ENV_TRUSTED_PROXIES, "2")
    assert load_trusted_proxies() == 2


def test_load_trusted_proxies_defaults_to_zero(cfg_file):
    """No config file and no env var: trust no proxy."""
    assert load_trusted_proxies() == 0


# ---------------------------------------------------------------------------
# Behaviour behind one trusted proxy
# ---------------------------------------------------------------------------


def test_localhost_guard_sees_the_real_client(tmp_db_dir, monkeypatch, caplog):
    """With allow_remote off, an internet client relayed by the proxy is refused
    and the log names the client, not the proxy."""
    app = _make_app(monkeypatch, trusted=1, allow_remote=False)
    with caplog.at_level(logging.WARNING):
        response = app.test_client().get("/login", **_via_proxy(_CLIENT_A))
    assert response.status_code == 403
    assert _CLIENT_A in caplog.text
    assert _PROXY not in caplog.text


def test_local_client_through_proxy_passes_guard(tmp_db_dir, monkeypatch):
    """A request the proxy received from localhost is treated as local."""
    app = _make_app(monkeypatch, trusted=1, allow_remote=False)
    response = app.test_client().get("/login", **_via_proxy("127.0.0.1"))
    assert response.status_code == 200


def test_spoofed_forwarded_for_is_ignored(tmp_db_dir, monkeypatch):
    """A client cannot claim to be localhost by sending its own X-Forwarded-For:
    with one trusted proxy only the entry that proxy appended is used."""
    app = _make_app(monkeypatch, trusted=1, allow_remote=False)
    response = app.test_client().get("/login", **_via_proxy(f"127.0.0.1, {_CLIENT_A}"))
    assert response.status_code == 403


@patch("routes.admin_routes.get_admin_credentials", return_value=(_USER, _HASH))
def test_login_rate_limit_is_per_client_behind_proxy(
    mock_creds, tmp_db_dir, monkeypatch
):
    """One client's failed logins no longer lock out everyone behind the proxy."""
    app = _make_app(monkeypatch, trusted=1, allow_remote=True)
    client = app.test_client()
    for _ in range(5):
        client.post(
            "/login",
            data={"username": _USER, "password": "wrong"},
            **_via_proxy(_CLIENT_A),
        )
    locked = client.post(
        "/login", data={"username": _USER, "password": _PASS}, **_via_proxy(_CLIENT_A)
    )
    assert locked.status_code == 429
    other = app.test_client().post(
        "/login", data={"username": _USER, "password": _PASS}, **_via_proxy(_CLIENT_B)
    )
    assert other.status_code == 302


def test_forwarded_proto_sets_the_scheme(tmp_db_dir, monkeypatch):
    """X-Forwarded-Proto from the trusted proxy becomes request.scheme."""
    app = _make_app(monkeypatch, trusted=1, allow_remote=True)

    @app.route("/_scheme_probe")
    def _scheme_probe() -> str:
        return request.scheme

    client = app.test_client()
    with client.session_transaction() as sess:
        sess["logged_in"] = True
    response = client.get(
        "/_scheme_probe", **_via_proxy(_CLIENT_A, **{"X-Forwarded-Proto": "https"})
    )
    assert response.get_data(as_text=True) == "https"


# ---------------------------------------------------------------------------
# No trusted proxy (the default)
# ---------------------------------------------------------------------------


def test_untrusted_forwarded_for_is_ignored_and_warned_once(
    tmp_db_dir, monkeypatch, caplog
):
    """Without the setting the header is not trusted (the proxy's address is
    used) and a one-time warning points at FINANCE_TRUSTED_PROXIES."""
    app = _make_app(monkeypatch, trusted=0, allow_remote=False)
    client = app.test_client()
    with caplog.at_level(logging.WARNING):
        first = client.get(
            "/login",
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
            headers={"X-Forwarded-For": _CLIENT_A},
        )
        client.get(
            "/login",
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
            headers={"X-Forwarded-For": _CLIENT_B},
        )
    # The header is ignored: the request counts as coming from localhost.
    assert first.status_code == 200
    warnings = [r for r in caplog.records if "X-Forwarded-For" in r.getMessage()]
    assert len(warnings) == 1
    assert config.ENV_TRUSTED_PROXIES in warnings[0].getMessage()


def test_no_warning_without_forwarded_header(tmp_db_dir, monkeypatch, caplog):
    """Direct requests (no proxy) log nothing about proxies."""
    app = _make_app(monkeypatch, trusted=0, allow_remote=False)
    with caplog.at_level(logging.WARNING):
        app.test_client().get("/login", environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert "X-Forwarded-For" not in caplog.text


def test_startup_logs_trusted_proxy_notice(tmp_db_dir, monkeypatch, caplog):
    """Enabling the setting is announced at startup with the direct-port caveat."""
    with caplog.at_level(logging.INFO):
        _make_app(monkeypatch, trusted=1, allow_remote=True)
    assert "Trusting 1 reverse proxy hop(s)" in caplog.text
