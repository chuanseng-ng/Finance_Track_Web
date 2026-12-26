"""Tests for setup.config: env overrides, credential resolution, startup checks."""

import logging
import os
import stat

import pytest
from flask import Flask
from werkzeug.security import check_password_hash, generate_password_hash

import routes.admin_routes as admin_routes
import setup.config as config
from setup.auth import load_allow_remote, make_localhost_guard

_ENV_VARS = (
    config.ENV_ALLOW_REMOTE,
    config.ENV_ADMIN_USERNAME,
    config.ENV_ADMIN_PASSWORD,
    config.ENV_ADMIN_PASSWORD_HASH,
)
_HASH = generate_password_hash("s3cret")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Isolate every test from ambient FINANCE_* vars and module caches."""
    for name in _ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    admin_routes._CREDENTIALS_CACHE.clear()
    config._LOGGED_REJECTIONS.clear()
    yield
    admin_routes._CREDENTIALS_CACHE.clear()
    config._LOGGED_REJECTIONS.clear()


@pytest.fixture
def cfg_file(tmp_path, monkeypatch):
    """Point both config readers at a temp YAML file; return a writer."""
    path = tmp_path / "user_config.yaml"
    monkeypatch.setattr(admin_routes, "CONFIG_PATH", str(path))
    monkeypatch.setattr("setup.auth._CONFIG_PATH", str(path))

    def write(text: str, bump: int = 0) -> None:
        path.write_text(text, encoding="utf-8")
        if bump:
            st = os.stat(path)
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + bump))

    return write


# ---------------------------------------------------------------------------
# env parsing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("true", True), ("1", True), ("YES", True), ("off", False), ("False", False)],
)
def test_env_bool_parses(monkeypatch, raw, expected):
    """Common truthy/falsy spellings are recognised."""
    monkeypatch.setenv(config.ENV_ALLOW_REMOTE, raw)
    assert config.env_bool(config.ENV_ALLOW_REMOTE) is expected


def test_env_bool_unset_or_invalid(monkeypatch, caplog):
    """Unset/empty gives None; garbage gives None with a warning."""
    assert config.env_bool(config.ENV_ALLOW_REMOTE) is None
    monkeypatch.setenv(config.ENV_ALLOW_REMOTE, "  ")
    assert config.env_bool(config.ENV_ALLOW_REMOTE) is None
    monkeypatch.setenv(config.ENV_ALLOW_REMOTE, "maybe")
    with caplog.at_level(logging.WARNING):
        assert config.env_bool(config.ENV_ALLOW_REMOTE) is None
    assert "maybe" in caplog.text


def test_load_allow_remote_env_wins_over_yaml(cfg_file, monkeypatch):
    """FINANCE_ALLOW_REMOTE overrides allow_remote in either direction."""
    cfg_file("allow_remote: false\n")
    assert load_allow_remote() is False
    monkeypatch.setenv(config.ENV_ALLOW_REMOTE, "true")
    assert load_allow_remote() is True
    cfg_file("allow_remote: true\n")
    monkeypatch.setenv(config.ENV_ALLOW_REMOTE, "false")
    assert load_allow_remote() is False


def test_load_allow_remote_defaults_false_without_config(cfg_file):
    """No config file and no env var keeps the secure default."""
    assert load_allow_remote() is False


# ---------------------------------------------------------------------------
# credential resolution
# ---------------------------------------------------------------------------


def test_is_password_hash():
    """Only werkzeug-style scrypt/pbkdf2 hashes are accepted."""
    assert config.is_password_hash(_HASH)
    assert config.is_password_hash(generate_password_hash("x", method="pbkdf2"))
    assert not config.is_password_hash("plaintext")
    assert not config.is_password_hash("md5:abc$def$ghi")


def test_resolve_prefers_hash_over_plaintext():
    """A YAML hash wins over a YAML plaintext password."""
    user, pw_hash, plain = config.resolve_admin_credentials(
        {"admin_username": "u", "admin_password": "p", "admin_password_hash": _HASH}
    )
    assert (user, pw_hash, plain) == ("u", _HASH, None)


def test_resolve_env_wins(monkeypatch):
    """Env username/password override the YAML values."""
    monkeypatch.setenv(config.ENV_ADMIN_USERNAME, "envuser")
    monkeypatch.setenv(config.ENV_ADMIN_PASSWORD, "envpass")
    user, pw_hash, plain = config.resolve_admin_credentials(
        {"admin_username": "u", "admin_password_hash": _HASH}
    )
    assert (user, pw_hash, plain) == ("envuser", None, "envpass")


def test_resolve_rejects_malformed_hash(monkeypatch, caplog):
    """A malformed hash is logged and treated as unset."""
    monkeypatch.setenv(config.ENV_ADMIN_PASSWORD_HASH, "not-a-hash")
    with caplog.at_level(logging.ERROR):
        _, pw_hash, plain = config.resolve_admin_credentials({})
    assert pw_hash is None and plain is None
    assert config.ENV_ADMIN_PASSWORD_HASH in caplog.text


def test_get_admin_credentials_uses_stored_hash(cfg_file, monkeypatch):
    """A configured hash is returned verbatim, never re-hashed."""
    cfg_file(f'admin_username: admin\nadmin_password_hash: "{_HASH}"\n')
    calls = []
    monkeypatch.setattr(
        admin_routes, "generate_password_hash", lambda p: calls.append(p)
    )
    assert admin_routes.get_admin_credentials() == ("admin", _HASH)
    assert calls == []


def test_get_admin_credentials_plaintext_hashed_once(cfg_file, monkeypatch, caplog):
    """Plaintext is hashed once (with a deprecation warning) and then cached."""
    cfg_file("admin_username: admin\nadmin_password: pw\n")
    real = admin_routes.generate_password_hash
    calls = []

    def counting(p):
        calls.append(p)
        return real(p)

    monkeypatch.setattr(admin_routes, "generate_password_hash", counting)
    with caplog.at_level(logging.WARNING):
        first = admin_routes.get_admin_credentials()
        second = admin_routes.get_admin_credentials()
    assert first == second
    assert first[0] == "admin" and check_password_hash(first[1], "pw")
    assert calls == ["pw"]
    assert "deprecated" in caplog.text


def test_get_admin_credentials_reloads_on_config_change(cfg_file):
    """Editing the YAML (new mtime/size) takes effect without a restart."""
    cfg_file("admin_username: admin\nadmin_password: pw\n")
    user, pw_hash = admin_routes.get_admin_credentials()
    assert user == "admin" and check_password_hash(pw_hash, "pw")
    cfg_file("admin_username: other\nadmin_password: newpw\n", bump=10**9)
    user, pw_hash = admin_routes.get_admin_credentials()
    assert user == "other" and check_password_hash(pw_hash, "newpw")


def test_get_admin_credentials_env_overrides_yaml(cfg_file, monkeypatch):
    """Env vars win over the YAML, and changing them invalidates the cache."""
    cfg_file("admin_username: admin\nadmin_password: pw\n")
    admin_routes.get_admin_credentials()
    monkeypatch.setenv(config.ENV_ADMIN_USERNAME, "envuser")
    monkeypatch.setenv(config.ENV_ADMIN_PASSWORD_HASH, _HASH)
    assert admin_routes.get_admin_credentials() == ("envuser", _HASH)


def test_get_admin_credentials_missing_file(cfg_file):
    """No file and no env vars gives (None, None)."""
    assert admin_routes.get_admin_credentials() == (None, None)


# ---------------------------------------------------------------------------
# localhost guard
# ---------------------------------------------------------------------------


def _guarded_app(allow_remote: bool) -> Flask:
    app = Flask(__name__)
    app.before_request(make_localhost_guard(allow_remote))
    app.add_url_rule("/", "index", lambda: "ok")
    return app


def test_guard_403_has_body_and_logs_once_per_address(caplog):
    """A rejected address gets an explanatory 403 and is logged only once."""
    client = _guarded_app(False).test_client()
    remote = {"REMOTE_ADDR": "172.17.0.1"}
    with caplog.at_level(logging.WARNING, logger="setup.config"):
        first = client.get("/", environ_base=remote)
        second = client.get("/", environ_base=remote)
        client.get("/", environ_base={"REMOTE_ADDR": "10.0.0.5"})
    assert first.status_code == second.status_code == 403
    assert b"FINANCE_ALLOW_REMOTE=true" in first.data
    assert caplog.text.count("172.17.0.1") == 1
    assert caplog.text.count("10.0.0.5") == 1


def test_guard_allows_localhost_and_remote_when_enabled():
    """Localhost always passes; remote passes when allow_remote is True."""
    assert _guarded_app(False).test_client().get("/").status_code == 200
    remote = {"REMOTE_ADDR": "172.17.0.1"}
    client = _guarded_app(True).test_client()
    assert client.get("/", environ_base=remote).status_code == 200


# ---------------------------------------------------------------------------
# startup checks
# ---------------------------------------------------------------------------


def test_startup_warns_in_container_without_allow_remote(tmp_path, monkeypatch, caplog):
    """allow_remote=false inside a container logs a 403 warning."""
    dockerenv = tmp_path / ".dockerenv"
    dockerenv.touch()
    monkeypatch.setattr(config, "_DOCKERENV", dockerenv)
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path / "data"))
    with caplog.at_level(logging.WARNING, logger="setup.config"):
        config.log_startup_warnings(False, ("admin", _HASH))
    assert "appears to run in a container" in caplog.text
    assert "not configured" not in caplog.text

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="setup.config"):
        config.log_startup_warnings(True, ("admin", _HASH))
    assert caplog.text == ""


def test_startup_warns_when_credentials_unset(tmp_path, monkeypatch, caplog):
    """Missing admin credentials are reported at startup."""
    monkeypatch.setattr(config, "_DOCKERENV", tmp_path / "absent")
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path / "data"))
    with caplog.at_level(logging.WARNING, logger="setup.config"):
        config.log_startup_warnings(False, (None, None))
    assert "Admin credentials are not configured" in caplog.text
    assert "container" not in caplog.text


def test_check_data_dir_writable_ok(tmp_path):
    """A writable directory (created on demand) passes."""
    assert config.check_data_dir_writable(tmp_path / "new" / "dir") is True


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="root bypasses directory permissions",
)
def test_check_data_dir_not_writable_logs_error(tmp_path, caplog):
    """A read-only directory logs a clear error naming the dir and uid."""
    ro = tmp_path / "ro"
    ro.mkdir()
    ro.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        with caplog.at_level(logging.ERROR, logger="setup.config"):
            assert config.check_data_dir_writable(ro) is False
    finally:
        ro.chmod(stat.S_IRWXU)
    assert str(ro) in caplog.text
    assert f"uid {os.getuid()}" in caplog.text


def test_check_data_dir_oserror_logs_error(tmp_path, monkeypatch, caplog):
    """Any OSError while probing the directory is reported (root-safe)."""

    def boom(*_args, **_kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(config.tempfile, "TemporaryFile", boom)
    with caplog.at_level(logging.ERROR, logger="setup.config"):
        assert config.check_data_dir_writable(tmp_path) is False
    assert "not writable" in caplog.text and "PUID/PGID" in caplog.text


def test_data_dir_env_override(tmp_path, monkeypatch):
    """data_dir honours FINANCE_DB_DIR."""
    monkeypatch.setenv("FINANCE_DB_DIR", str(tmp_path))
    assert config.data_dir() == tmp_path


# ---------------------------------------------------------------------------
# hash-generation CLI
# ---------------------------------------------------------------------------


def test_cli_prints_hash(monkeypatch, capsys):
    """python -m setup.config prints a verifiable hash."""
    monkeypatch.setattr(config.getpass, "getpass", lambda _prompt: "pw")
    assert config.main() == 0
    assert check_password_hash(capsys.readouterr().out.strip(), "pw")


@pytest.mark.parametrize("answers", [["", ""], ["a", "b"]])
def test_cli_rejects_empty_or_mismatch(monkeypatch, answers):
    """Empty or mismatched passwords exit non-zero."""
    it = iter(answers)
    monkeypatch.setattr(config.getpass, "getpass", lambda _prompt: next(it))
    assert config.main() == 1


# --- optional everyday app user -------------------------------------------

_APP_HASH = generate_password_hash("app-pass")


@pytest.fixture
def no_app_env(monkeypatch):
    monkeypatch.delenv(config.ENV_APP_USERNAME, raising=False)
    monkeypatch.delenv(config.ENV_APP_PASSWORD_HASH, raising=False)


def test_resolve_app_credentials_unset(no_app_env, caplog):
    with caplog.at_level(logging.ERROR):
        assert config.resolve_app_credentials({}) == (None, None)
    assert caplog.text == ""


def test_resolve_app_credentials_from_yaml(no_app_env):
    cfg = {"app_username": " everyday ", "app_password_hash": _APP_HASH}
    assert config.resolve_app_credentials(cfg) == ("everyday", _APP_HASH)


def test_resolve_app_credentials_env_wins(no_app_env, monkeypatch):
    other = generate_password_hash("other")
    monkeypatch.setenv(config.ENV_APP_USERNAME, "env-user")
    monkeypatch.setenv(config.ENV_APP_PASSWORD_HASH, other)
    cfg = {"app_username": "yaml-user", "app_password_hash": _APP_HASH}
    assert config.resolve_app_credentials(cfg) == ("env-user", other)


@pytest.mark.parametrize(
    ("cfg", "message"),
    [
        ({"app_username": "everyday"}, "Only one of"),
        ({"app_password_hash": _APP_HASH}, "Only one of"),
        ({"app_username": "u", "app_password_hash": "plaintext"}, "not a valid"),
    ],
)
def test_resolve_app_credentials_rejects_partial_or_bad(
    no_app_env, caplog, cfg, message
):
    with caplog.at_level(logging.ERROR):
        assert config.resolve_app_credentials(cfg) == (None, None)
    assert message in caplog.text


def test_get_app_credentials_reads_config(tmp_path, monkeypatch, no_app_env):
    cfg = tmp_path / "user_config.yaml"
    cfg.write_text(f"app_username: everyday\napp_password_hash: '{_APP_HASH}'\n")
    monkeypatch.setattr(admin_routes, "CONFIG_PATH", str(cfg))
    admin_routes._APP_CREDENTIALS_CACHE.clear()
    user, pw_hash = admin_routes.get_app_credentials()
    assert user == "everyday" and check_password_hash(pw_hash, "app-pass")


def test_startup_warns_when_only_the_app_user_is_set(caplog):
    with caplog.at_level(logging.WARNING):
        config.log_startup_warnings(True, (None, None), 0, ("everyday", _APP_HASH))
    assert "the app user can log in, but nobody can open the admin panel" in caplog.text
