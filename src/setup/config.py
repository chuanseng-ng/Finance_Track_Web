"""Runtime configuration helpers: env-var overrides and startup diagnostics.

Environment variables take precedence over ``cfg/user_config.yaml`` so a
container can be configured with ``docker run -e ...`` without baking secrets
into the image:

- ``FINANCE_ALLOW_REMOTE`` (``true``/``false``) overrides ``allow_remote``.
- ``FINANCE_ADMIN_USERNAME`` overrides ``admin_username``.
- ``FINANCE_ADMIN_PASSWORD_HASH`` overrides ``admin_password_hash`` (preferred).
- ``FINANCE_ADMIN_PASSWORD`` overrides ``admin_password`` (plaintext, deprecated).
- ``FINANCE_APP_USERNAME`` / ``FINANCE_APP_PASSWORD_HASH`` override
  ``app_username`` / ``app_password_hash``: an optional everyday user for the app
  login that cannot open the admin panel.
- ``FINANCE_TRUSTED_PROXIES`` (``0``-``5``) overrides ``trusted_proxies``.

Run ``python -m setup.config`` (from ``src/``) to generate a password hash.
"""

from __future__ import annotations

import getpass
import logging
import os
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from flask import Response
from werkzeug.security import generate_password_hash

logger = logging.getLogger(__name__)

ENV_ALLOW_REMOTE = "FINANCE_ALLOW_REMOTE"
ENV_ADMIN_USERNAME = "FINANCE_ADMIN_USERNAME"
ENV_ADMIN_PASSWORD = "FINANCE_ADMIN_PASSWORD"
ENV_ADMIN_PASSWORD_HASH = "FINANCE_ADMIN_PASSWORD_HASH"
ENV_APP_USERNAME = "FINANCE_APP_USERNAME"
ENV_APP_PASSWORD_HASH = "FINANCE_APP_PASSWORD_HASH"
ENV_TRUSTED_PROXIES = "FINANCE_TRUSTED_PROXIES"

# More proxy hops than this is almost certainly a typo.
MAX_TRUSTED_PROXIES = 5

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})

# werkzeug hash methods we accept in admin_password_hash.
_HASH_METHODS = frozenset({"scrypt", "pbkdf2"})

_DOCKERENV = Path("/.dockerenv")

# Remote addresses already logged by the localhost guard (bounded so a scan
# from many addresses cannot grow it without limit).
_LOGGED_REJECTIONS: set[str] = set()
_MAX_LOGGED_REJECTIONS = 1024

# Set once the untrusted X-Forwarded-For warning has been logged.
_FORWARDED_WARNING_LOGGED: list[bool] = [False]

FORBIDDEN_BODY = (
    "403 Forbidden: this server only accepts requests from localhost.\n"
    "Set FINANCE_ALLOW_REMOTE=true (or allow_remote: true in user_config.yaml) "
    "to allow network access, e.g. through a published Docker port.\n"
)


def env_str(name: str) -> str | None:
    """Return the env var's value, or None when it is unset or empty."""
    value = os.environ.get(name, "").strip()
    return value or None


def env_bool(name: str) -> bool | None:
    """Parse a boolean env var; None when unset, empty or unrecognised."""
    value = env_str(name)
    if value is None:
        return None
    lowered = value.lower()
    if lowered in _TRUE_VALUES:
        return True
    if lowered in _FALSE_VALUES:
        return False
    logger.warning("Ignoring %s=%r: expected true or false.", name, value)
    return None


def parse_trusted_proxies(value: Any, source: str) -> int:
    """Return the number of trusted proxy hops in *value* (0 when unset).

    Accepts a whole number from 0 to :data:`MAX_TRUSTED_PROXIES`; anything
    else is logged (naming *source*) and treated as 0, the safe default.
    """
    if value is None:
        return 0
    if not isinstance(value, bool):  # YAML true/false is not a hop count
        text = str(value).strip()
        if not text:
            return 0
        try:
            hops = int(text)
        except ValueError:
            hops = -1
        if 0 <= hops <= MAX_TRUSTED_PROXIES:
            return hops
    logger.warning(
        "Ignoring %s=%r: expected a number of proxies from 0 to %d.",
        source,
        value,
        MAX_TRUSTED_PROXIES,
    )
    return 0


def is_password_hash(value: str) -> bool:
    """Return True if *value* looks like a werkzeug password hash."""
    method, _, rest = value.partition(":")
    return method in _HASH_METHODS and rest.count("$") == 2


def admin_env_key() -> tuple[str | None, ...]:
    """Return the admin-credential env vars, for use as part of a cache key."""
    return (
        env_str(ENV_ADMIN_USERNAME),
        env_str(ENV_ADMIN_PASSWORD_HASH),
        env_str(ENV_ADMIN_PASSWORD),
    )


def app_env_key() -> tuple[str | None, ...]:
    """Return the app-user env vars, for use as part of a cache key."""
    return (env_str(ENV_APP_USERNAME), env_str(ENV_APP_PASSWORD_HASH))


def config_file_key(path: str | os.PathLike[str]) -> tuple[int, int] | None:
    """Return (mtime_ns, size) of the config file, or None when it is absent."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


# Parsed YAML config per path, keyed on the file's (mtime_ns, size).
_YAML_CACHE: dict[str, tuple[tuple[int, int], dict[str, Any]]] = {}


class ConfigUnreadableError(PermissionError):
    """user_config.yaml exists but this process may not read it."""


def _uid() -> str:
    getuid = getattr(os, "getuid", None)  # absent on Windows
    return str(getuid()) if getuid else "?"


def load_yaml_config(path: str | os.PathLike[str]) -> dict[str, Any]:
    """Return the YAML mapping in ``path`` (``{}`` if absent or not a mapping).

    Parsed once per change of the file's (mtime, size), so callers can ask on
    every request and still pick up an edited file without a restart. An
    absent file is not cached. The returned dict is a copy; mutating it does
    not affect the cache.
    """
    name = os.fspath(path)
    key = config_file_key(name)
    if key is not None:
        cached = _YAML_CACHE.get(name)
        if cached is not None and cached[0] == key:
            return dict(cached[1])
    try:
        with open(name, "r", encoding="utf-8") as fh:
            loaded = yaml.safe_load(fh)
    except FileNotFoundError:
        _YAML_CACHE.pop(name, None)
        return {}
    except PermissionError:
        raise ConfigUnreadableError(
            f"Cannot read {name}: permission denied for this process "
            f"(uid {_uid()}). Make the file readable by that user; in Docker, "
            "set PUID/PGID to the file's owner. See docs/deployment.md."
        ) from None
    config: dict[str, Any] = loaded if isinstance(loaded, dict) else {}
    if key is not None:
        _YAML_CACHE[name] = (key, config)
    return dict(config)


def clear_config_cache() -> None:
    """Drop all cached YAML configs (used by tests)."""
    _YAML_CACHE.clear()


def _str_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def resolve_admin_credentials(
    config: Mapping[str, Any],
) -> tuple[str | None, str | None, str | None]:
    """Return (username, password_hash, plaintext_password) with env overrides.

    Env vars win over YAML. Within each source a hash wins over plaintext.
    At most one of password_hash / plaintext_password is non-None. A malformed
    hash is logged and treated as unset.
    """
    username = env_str(ENV_ADMIN_USERNAME) or _str_or_none(config.get("admin_username"))

    env_hash = env_str(ENV_ADMIN_PASSWORD_HASH)
    env_plain = env_str(ENV_ADMIN_PASSWORD)
    if env_hash or env_plain:
        password_hash, plaintext = env_hash, (None if env_hash else env_plain)
        hash_source = ENV_ADMIN_PASSWORD_HASH
    else:
        password_hash = _str_or_none(config.get("admin_password_hash"))
        plaintext = (
            None if password_hash else _str_or_none(config.get("admin_password"))
        )
        hash_source = "admin_password_hash"

    if password_hash is not None and not is_password_hash(password_hash):
        logger.error(
            "%s is not a valid werkzeug password hash; admin login is disabled. "
            "Generate one with: python -m setup.config",
            hash_source,
        )
        password_hash = None
    return username, password_hash, plaintext


def resolve_app_credentials(
    config: Mapping[str, Any],
) -> tuple[str | None, str | None]:
    """Return (username, password_hash) of the everyday app user, env first.

    The app user can use the app (``/login``) but not the admin panel. It is
    optional: (None, None) when unset, or when only one of the two values is
    set or the hash is malformed (logged), so ``/login`` then accepts the admin
    credentials alone, as before. There is no plaintext form.
    """
    username = env_str(ENV_APP_USERNAME) or _str_or_none(config.get("app_username"))
    password_hash = env_str(ENV_APP_PASSWORD_HASH) or _str_or_none(
        config.get("app_password_hash")
    )
    if username is None and password_hash is None:
        return None, None
    if username is None or password_hash is None:
        logger.error(
            "Only one of app_username / app_password_hash (%s / %s) is set; "
            "the separate app user is disabled.",
            ENV_APP_USERNAME,
            ENV_APP_PASSWORD_HASH,
        )
        return None, None
    if not is_password_hash(password_hash):
        logger.error(
            "app_password_hash (%s) is not a valid werkzeug password hash; the "
            "separate app user is disabled. Generate one with: "
            "python -m setup.config",
            ENV_APP_PASSWORD_HASH,
        )
        return None, None
    return username, password_hash


def warn_plaintext_password() -> None:
    """Log the plaintext-password deprecation warning."""
    logger.warning(
        "A plaintext admin password is configured (admin_password / %s). "
        "This is deprecated: store a hash in admin_password_hash or %s instead "
        "(generate one with: python -m setup.config).",
        ENV_ADMIN_PASSWORD,
        ENV_ADMIN_PASSWORD_HASH,
    )


def forbidden_response(remote_addr: str | None) -> Response:
    """Build the localhost guard's 403, logging each rejected address once."""
    addr = remote_addr or "unknown"
    if addr not in _LOGGED_REJECTIONS and (
        len(_LOGGED_REJECTIONS) < _MAX_LOGGED_REJECTIONS
    ):
        _LOGGED_REJECTIONS.add(addr)
        logger.warning(
            "Rejected request from non-localhost address %s (allow_remote is "
            "false). Set %s=true to allow network access. Further requests "
            "from this address are not logged.",
            addr,
            ENV_ALLOW_REMOTE,
        )
    return Response(FORBIDDEN_BODY, status=403, mimetype="text/plain")


def warn_untrusted_forwarded_for(
    remote_addr: str | None, forwarded_for: str | None
) -> None:
    """Log once that requests carry X-Forwarded-For while no proxy is trusted.

    That header means a reverse proxy sits in front of the app, so the
    localhost guard, the login rate limit and the logs all see the proxy's
    address instead of the client's.
    """
    if not forwarded_for or _FORWARDED_WARNING_LOGGED[0]:
        return
    _FORWARDED_WARNING_LOGGED[0] = True
    logger.warning(
        "Requests arrive with an X-Forwarded-For header (from %s), so a reverse "
        "proxy appears to be in front of the app, but %s is 0. Every client "
        "looks like the proxy: the login rate limit is shared by all of them, "
        "and the localhost guard trusts whatever the proxy's address is. Set "
        "%s=1 (one proxy) if the app's port is reachable only through that "
        "proxy. Logged once.",
        remote_addr or "unknown",
        ENV_TRUSTED_PROXIES,
        ENV_TRUSTED_PROXIES,
    )


def is_containerised() -> bool:
    """Best-effort check for running inside a Docker container."""
    return _DOCKERENV.exists()


def data_dir() -> Path:
    """Return the configured DB directory (same rule as setup_db.data_root)."""
    base = os.environ.get("FINANCE_DB_DIR")
    return Path(base) if base else Path(__file__).resolve().parents[2] / "data"


def check_data_dir_writable(path: Path | None = None) -> bool:
    """Return True if the DB directory exists (or can be created) and is writable.

    Logs a clear error naming the directory and the process uid/gid otherwise.
    """
    target = path if path is not None else data_dir()
    try:
        target.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=target):
            pass
    except OSError as exc:
        uid = os.getuid() if hasattr(os, "getuid") else "?"
        gid = os.getgid() if hasattr(os, "getgid") else "?"
        logger.error(
            "Data directory %s is not writable by uid %s gid %s (%s). The app "
            "cannot create its SQLite databases. Fix the host folder's "
            "ownership (e.g. chown -R %s:%s <host dir>) or, in Docker, start "
            "the container without --user and set PUID/PGID to the folder "
            "owner's ids.",
            target,
            uid,
            gid,
            exc.strerror or exc,
            uid,
            gid,
        )
        return False
    return True


def log_startup_warnings(
    allow_remote: bool,
    credentials: tuple[str | None, str | None],
    trusted_proxies: int = 0,
    app_credentials: tuple[str | None, str | None] = (None, None),
) -> None:
    """Log configuration problems that otherwise fail silently at runtime."""
    if trusted_proxies:
        logger.info(
            "Trusting %d reverse proxy hop(s): client addresses and the scheme "
            "come from X-Forwarded-For / X-Forwarded-Proto. Make sure the app's "
            "own port is reachable only through the proxy; a client that can "
            "reach it directly can fake its address.",
            trusted_proxies,
        )
    if not allow_remote and is_containerised():
        logger.warning(
            "allow_remote is false and the app appears to run in a container: "
            "requests through a published port come from the Docker bridge, "
            "not localhost, and will get 403. Set %s=true to allow them.",
            ENV_ALLOW_REMOTE,
        )
    username, password_hash = credentials
    if (username is None or password_hash is None) and None not in app_credentials:
        logger.warning(
            "Admin credentials are not configured: the app user can log in, but "
            "nobody can open the admin panel or import Excel. Set %s and %s (or "
            "admin_username/admin_password_hash in user_config.yaml).",
            ENV_ADMIN_USERNAME,
            ENV_ADMIN_PASSWORD_HASH,
        )
    elif username is None or password_hash is None:
        logger.warning(
            "Admin credentials are not configured, so nobody can log in. Set "
            "%s and %s (or admin_username/admin_password_hash in "
            "user_config.yaml).",
            ENV_ADMIN_USERNAME,
            ENV_ADMIN_PASSWORD_HASH,
        )
    check_data_dir_writable()


def main() -> int:
    """CLI: prompt for a password and print its werkzeug hash."""
    password = getpass.getpass("Password to hash: ")
    if not password:
        print("Password must not be empty.", file=sys.stderr)
        return 1
    if getpass.getpass("Repeat password: ") != password:
        print("Passwords do not match.", file=sys.stderr)
        return 1
    print(generate_password_hash(password))
    return 0


if __name__ == "__main__":
    sys.exit(main())
