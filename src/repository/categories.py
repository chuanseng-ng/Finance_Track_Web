"""The fixed category list: forms offer only these, and writes must use one.

Names are case-insensitive (``COLLATE NOCASE``) and trimmed. :func:`canonical`
maps what a client sent to the stored spelling (or raises
:class:`~repository.errors.InvalidEdit`), so every new or edited row uses a
listed category. Admins edit the list (:func:`add`, :func:`rename`,
:func:`remove`; renaming onto a listed name merges the two); the Excel
importer adds the categories its workbooks use
(:func:`setup.migrations.sync_categories`).
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass

from flask_babel import gettext, ngettext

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
        raise InvalidEdit(gettext("Category must be text."))
    if _INVALID_CHARS.search(value.replace(" ", "")):
        raise InvalidEdit(gettext("Category cannot contain control characters."))
    name = " ".join(value.split())
    if not name:
        raise InvalidEdit(gettext("Category cannot be empty."))
    if len(name) > MAX_NAME_LENGTH:
        raise InvalidEdit(
            gettext(
                "%(field)s must be at most %(count)s characters.",
                field=gettext("Category"),
                count=MAX_NAME_LENGTH,
            )
        )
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
            gettext(
                "Unknown category '%(name)s'. Pick one from the list; an admin can "
                "add categories under Admin > Categories.",
                name=name,
            )
        )
    return str(row[0])


def add(value: object) -> str:
    """Add a category; return its name. InvalidEdit if invalid or listed."""
    name = clean_name(value)
    with closing(get_db()) as conn:
        try:
            conn.execute(f"INSERT INTO {CATEGORY_TABLE} (name) VALUES (?)", (name,))
        except sqlite3.IntegrityError:
            raise InvalidEdit(
                gettext("Category '%(name)s' already exists.", name=name)
            ) from None
        conn.commit()
    return name


def _name_of(conn: sqlite3.Connection, category_id: int) -> str:
    row = conn.execute(
        f"SELECT name FROM {CATEGORY_TABLE} WHERE id = ?", (category_id,)
    ).fetchone()
    if row is None:
        raise RecordNotFound(category_id)
    return str(row[0])


@dataclass(frozen=True)
class Renamed:
    """What :func:`rename` did."""

    name: str  # the category's name now (the target's spelling after a merge)
    rows: int  # expenses, recurring rows and budgets moved to ``name``
    merged: bool  # True when renamed onto another listed category
    budgets_dropped: tuple[int, ...] = ()  # years whose duplicate budget went


def rename(category_id: int, value: object) -> Renamed:
    """Rename a category and every row that uses it, in one transaction.

    Renaming onto another listed category (in any case) merges the two: every
    row moves to that category (its stored spelling) and the renamed entry
    leaves the list. Where both had a budget for the same year, one is kept:
    the live one, and the target's when both are live or both deleted; the
    other is dropped and its year reported. A case-only change of the same
    category ("food" -> "Food") is a plain rename. Rows are counted live and
    deleted. RecordNotFound for an unknown id.
    """
    new = clean_name(value)
    with closing(get_db()) as conn:
        try:
            result = _rename(conn, category_id, new)
        except BaseException:
            conn.rollback()
            raise
        conn.commit()
    return result


def _rename(conn: sqlite3.Connection, category_id: int, new: str) -> Renamed:
    old = _name_of(conn, category_id)
    target = conn.execute(
        f"SELECT name FROM {CATEGORY_TABLE} WHERE name = ? AND id <> ?",
        (new, category_id),
    ).fetchone()
    dropped: list[int] = []
    if target is None:
        conn.execute(
            f"UPDATE {CATEGORY_TABLE} SET name = ? WHERE id = ?", (new, category_id)
        )
    else:
        new = str(target[0])
        dropped = _drop_clashing_budgets(conn, old, new)
        conn.execute(f"DELETE FROM {CATEGORY_TABLE} WHERE id = ?", (category_id,))
    rows = sum(
        conn.execute(
            f"UPDATE {table} SET category = ? WHERE {_USES}", (new, old)
        ).rowcount
        for table in CATEGORY_TABLES
    )
    # Keep the alert dedupe log in step (one email per category/month); a month
    # both categories already alerted on keeps the target's entry.
    conn.execute(
        f"UPDATE OR IGNORE budget_alert_log SET category = ? WHERE {_USES}", (new, old)
    )
    conn.execute(f"DELETE FROM budget_alert_log WHERE {_USES}", (old,))
    return Renamed(new, rows, target is not None, tuple(dropped))


def _drop_clashing_budgets(conn: sqlite3.Connection, old: str, new: str) -> list[int]:
    """Before a merge, keep one budget per year that both categories budget.

    ``UNIQUE(year, category)`` covers deleted rows too. The live budget is kept
    (the target's if both are live, or both deleted); returns the years whose
    other budget was deleted.
    """
    clashes = conn.execute(
        "SELECT s.year, s.id, s.deleted_at IS NULL, t.id, t.deleted_at IS NULL "
        "FROM budgets s JOIN budgets t ON t.year = s.year "
        "WHERE TRIM(s.category) = ? COLLATE NOCASE "
        "AND TRIM(t.category) = ? COLLATE NOCASE ORDER BY s.year",
        (old, new),
    ).fetchall()
    for _year, source_id, source_live, target_id, target_live in clashes:
        lose = target_id if source_live and not target_live else source_id
        conn.execute("DELETE FROM budgets WHERE id = ?", (lose,))
    return [int(row[0]) for row in clashes]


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
                ngettext(
                    "'%(name)s' is used by %(num)s row (including Recently deleted), "
                    "so it cannot be removed. To fold it into another category, "
                    "rename it to that category's name.",
                    "'%(name)s' is used by %(num)s rows (including Recently deleted), "
                    "so it cannot be removed. To fold it into another category, "
                    "rename it to that category's name.",
                    uses,
                    name=name,
                )
            )
        conn.execute(f"DELETE FROM {CATEGORY_TABLE} WHERE id = ?", (category_id,))
        conn.commit()
    return name
