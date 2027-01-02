"""The accounts an admin adds for other people (``accounts.db``).

Each account's money data is its own ``finance.db`` in ``users/<id>/`` under
the data directory; :func:`setup.setup_db.db_path` picks it from the session.
The configured admin and everyday logins are not listed here: they share the
``finance.db`` in the data directory itself.
"""

from __future__ import annotations

import secrets
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache

from flask_babel import gettext
from werkzeug.security import check_password_hash, generate_password_hash

from repository.common import deleted_stamp
from repository.errors import InvalidEdit, RecordNotFound
from setup.setup_db import data_root

ACCOUNTS_FILENAME = "accounts.db"
MAX_USERNAME_LENGTH = 50
MIN_PASSWORD_LENGTH = 8

_COLUMNS = "id, username, password_hash, active, version, created_at"


@dataclass(frozen=True)
class Account:
    """One account. ``version`` grows whenever its open sessions must end."""

    id: str
    username: str
    password_hash: str
    active: bool
    version: int
    created_at: str


def _open() -> sqlite3.Connection:
    conn = sqlite3.connect(str(data_root() / ACCOUNTS_FILENAME))
    conn.execute("PRAGMA busy_timeout = 5000")
    # The id names the data folder, so it is random: a number could be given
    # out again after a restore and open someone else's folder.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL)
        """
    )
    return conn


def _find(condition: str, value: str) -> Account | None:
    """The account matching one fixed condition; never creates the file."""
    if not (data_root() / ACCOUNTS_FILENAME).is_file():
        return None
    with closing(_open()) as conn:
        row = conn.execute(
            f"SELECT {_COLUMNS} FROM accounts WHERE {condition}", (value,)
        ).fetchone()
    return _account(row) if row else None


def _account(row: tuple[str, str, str, int, int, str]) -> Account:
    return Account(row[0], row[1], row[2], bool(row[3]), row[4], row[5])


def get(account_id: str) -> Account | None:
    """Return one account, or None."""
    return _find("id = ?", account_id)


def list_accounts() -> list[Account]:
    """Every account, A-Z."""
    if not (data_root() / ACCOUNTS_FILENAME).is_file():
        return []
    with closing(_open()) as conn:
        rows = conn.execute(
            f"SELECT {_COLUMNS} FROM accounts ORDER BY username"
        ).fetchall()
    return [_account(row) for row in rows]


@lru_cache(maxsize=1)
def _no_account_hash() -> str:
    return generate_password_hash(secrets.token_hex(16))


def verify(username: str, password: str) -> Account | None:
    """Return the active account these credentials open, or None.

    A password is always hashed, so the time taken does not tell whether the
    username exists.
    """
    account = _find("username = ?", username.strip())
    stored = account.password_hash if account else _no_account_hash()
    matches = check_password_hash(stored, password)
    return account if account and account.active and matches else None


def _password_hash(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise InvalidEdit(
            gettext(
                "The password must have at least %(count)s characters.",
                count=MIN_PASSWORD_LENGTH,
            )
        )
    return generate_password_hash(password)


def add(username: str, password: str, reserved: list[str]) -> Account:
    """Create an account. *reserved* are the configured logins' usernames."""
    name = " ".join(username.split())
    if not name or not name.isprintable():
        raise InvalidEdit(gettext("Enter a username."))
    if len(name) > MAX_USERNAME_LENGTH:
        raise InvalidEdit(
            gettext(
                "%(field)s must be at most %(count)s characters.",
                field=gettext("Username"),
                count=MAX_USERNAME_LENGTH,
            )
        )
    taken = InvalidEdit(gettext("The username '%(name)s' is taken.", name=name))
    if name.casefold() in {r.casefold() for r in reserved}:
        raise taken
    account = Account(
        secrets.token_hex(16), name, _password_hash(password), True, 1, deleted_stamp()
    )
    try:
        with closing(_open()) as conn, conn:
            conn.execute(
                f"INSERT INTO accounts ({_COLUMNS}) VALUES (?, ?, ?, 1, 1, ?)",
                (account.id, name, account.password_hash, account.created_at),
            )
    except sqlite3.IntegrityError:
        raise taken from None
    return account


def set_password(account_id: str, password: str) -> Account:
    """Change the password and end the account's open sessions."""
    return _update(account_id, "password_hash", _password_hash(password))


def set_active(account_id: str, active: bool) -> Account:
    """Turn the account on or off; turning it off ends its open sessions."""
    return _update(account_id, "active", int(active))


def _update(account_id: str, column: str, value: str | int) -> Account:
    with closing(_open()) as conn, conn:
        conn.execute(
            f"UPDATE accounts SET {column} = ?, version = version + 1 WHERE id = ?",
            (value, account_id),
        )
    account = get(account_id)
    if account is None:
        raise RecordNotFound("account", account_id)
    return account
