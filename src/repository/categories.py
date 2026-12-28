"""The fixed category list: forms offer only these, and writes must use one.

Names are case-insensitive (``COLLATE NOCASE``) and trimmed. :func:`canonical`
maps what a client sent to the stored spelling (or raises
:class:`~repository.errors.InvalidEdit`), so every new or edited row uses a
listed category. Admins edit the list (:func:`add`, :func:`rename`,
:func:`remove`); the Excel importer adds the categories its workbooks use
(:func:`setup.migrations.sync_categories`).
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass

from repository.errors import InvalidEdit, RecordNotFound
from setup.migrations import CATEGORY_TABLE, CATEGORY_TABLES
from setup.setup_db import get_db, read_db

MAX_NAME_LENGTH = 40
# No control characters; anything else printable is fine ("Food & Drinks").
_INVALID_CHARS = re.compile(r"[\x00-\x1f\x7f]")
# Rows that use a category: trimmed and case-insensitive, like the list itself.
_USES = "TRIM(category) = ? COLLATE NOCASE"


@dataclass(frozen=True)
class Category:
    """A listed category and how many rows (live or deleted) use it."""

    id: int
    name: str
    uses: int


def clean_name(value: object) -> str:
    """Return ``value`` as a category name (trimmed, inner spaces collapsed).

    Raises InvalidEdit for a non-string, empty, too long or control-character
    name.
    """
    if not isinstance(value, str):
        raise InvalidEdit("Category must be text.")
    if _INVALID_CHARS.search(value.replace(" ", "")):
        raise InvalidEdit("Category cannot contain control characters.")
    name = " ".join(value.split())
    if not name:
        raise InvalidEdit("Category cannot be empty.")
    if len(name) > MAX_NAME_LENGTH:
        raise InvalidEdit(f"Category must be at most {MAX_NAME_LENGTH} characters.")
    return name


def names() -> list[str]:
    """Every listed category name, A-Z (case-insensitive)."""
    with read_db() as conn:
        return [
            row[0]
            for row in conn.execute(
                f"SELECT name FROM {CATEGORY_TABLE} ORDER BY name COLLATE NOCASE"
            )
        ]


def list_with_usage() -> list[Category]:
    """Every listed category with its row count (live and deleted), A-Z."""
    usage = " + ".join(
        f"(SELECT COUNT(*) FROM {table} WHERE TRIM(category) = c.name COLLATE NOCASE)"
        for table in CATEGORY_TABLES
    )
    with read_db() as conn:
        return [
            Category(cid, name, uses)
            for cid, name, uses in conn.execute(
                f"SELECT c.id, c.name, {usage} FROM {CATEGORY_TABLE} c "
                "ORDER BY c.name COLLATE NOCASE"
            )
        ]


def canonical(value: object) -> str:
    """Return the listed spelling of category ``value``.

    Raises InvalidEdit (its message is shown to the user) when it is not listed.
    """
    name = clean_name(value)
    with read_db() as conn:
        row = conn.execute(
            f"SELECT name FROM {CATEGORY_TABLE} WHERE name = ?", (name,)
        ).fetchone()
    if row is None:
        raise InvalidEdit(
            f"Unknown category '{name}'. Pick one from the list; an admin can "
            "add categories under Admin > Categories."
        )
    return str(row[0])


def add(value: object) -> str:
    """Add a category; return its name. InvalidEdit if invalid or listed."""
    name = clean_name(value)
    with closing(get_db()) as conn:
        try:
            conn.execute(f"INSERT INTO {CATEGORY_TABLE} (name) VALUES (?)", (name,))
        except sqlite3.IntegrityError:
            raise InvalidEdit(f"Category '{name}' already exists.") from None
        conn.commit()
    return name


def _name_of(conn: sqlite3.Connection, category_id: int) -> str:
    row = conn.execute(
        f"SELECT name FROM {CATEGORY_TABLE} WHERE id = ?", (category_id,)
    ).fetchone()
    if row is None:
        raise RecordNotFound(category_id)
    return str(row[0])


def rename(category_id: int, value: object) -> tuple[str, int]:
    """Rename a category and every row that uses it, in one transaction.

    Returns ``(new name, rows renamed)``, counting expenses, recurring rows
    and budgets (live and deleted). A case-only change ("food" -> "Food") is
    allowed; renaming onto another listed category is not (InvalidEdit).
    RecordNotFound for an unknown id.
    """
    new = clean_name(value)
    with closing(get_db()) as conn:
        old = _name_of(conn, category_id)
        clash = conn.execute(
            f"SELECT 1 FROM {CATEGORY_TABLE} WHERE name = ? AND id <> ?",
            (new, category_id),
        ).fetchone()
        if clash:
            raise InvalidEdit(f"Category '{new}' already exists.")
        try:
            conn.execute(
                f"UPDATE {CATEGORY_TABLE} SET name = ? WHERE id = ?",
                (new, category_id),
            )
            renamed = sum(
                conn.execute(
                    f"UPDATE {table} SET category = ? WHERE {_USES}", (new, old)
                ).rowcount
                for table in CATEGORY_TABLES
            )
            # Keep the alert dedupe log in step (one email per category/month).
            conn.execute(
                f"UPDATE OR IGNORE budget_alert_log SET category = ? WHERE {_USES}",
                (new, old),
            )
        except sqlite3.IntegrityError:
            conn.rollback()
            raise InvalidEdit(
                f"Cannot rename '{old}' to '{new}': a budget for '{new}' "
                "already exists in the same year."
            ) from None
        conn.commit()
    return new, renamed


def remove(category_id: int) -> str:
    """Remove an unused category; return its name.

    A category that any row uses (live or in "Recently deleted") cannot be
    removed (InvalidEdit naming the count): rename it instead.
    RecordNotFound for an unknown id.
    """
    with closing(get_db()) as conn:
        name = _name_of(conn, category_id)
        uses = sum(
            conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {_USES}", (name,)
            ).fetchone()[0]
            for table in CATEGORY_TABLES
        )
        if uses:
            raise InvalidEdit(
                f"'{name}' is used by {uses} row{'s' if uses != 1 else ''} "
                "(including Recently deleted), so it cannot be removed. "
                "Rename it instead."
            )
        conn.execute(f"DELETE FROM {CATEGORY_TABLE} WHERE id = ?", (category_id,))
        conn.commit()
    return name
