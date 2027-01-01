"""Forward-only schema-migration runner for finance.db (and legacy per-year files).

To add a migration, append a ``(target_version, step)`` tuple to MIGRATIONS,
where ``step`` is either SQL (multiple semicolon-separated statements are
supported) or a callable taking the open cursor. Never edit the *effect* of a
past entry or remove one: version numbers must be monotonically increasing.

Whether a step runs is decided by ``PRAGMA user_version``. Because that header
field can be reset by a restored/hand-copied file or an external tool, steps
that are not naturally idempotent (the cents conversion in particular) inspect
the data first and either skip themselves or refuse with
:class:`MigrationSafetyError` rather than corrupt it.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

MigrationStep = str | Callable[[sqlite3.Cursor], None]


class MigrationSafetyError(sqlite3.DatabaseError):
    """A pending migration refused to run because the data contradicts it.

    Subclasses :class:`sqlite3.DatabaseError` so callers that already treat DB
    errors as fatal for the request (e.g. ``/healthz`` -> 503) handle it too.
    The migration transaction is rolled back before this is raised, so the
    file is left exactly as it was (data and ``user_version``).
    """


# Money columns per table (mirrors setup.money.MONEY_COLUMNS, which is a flat
# set of names). budget_alert_log.threshold is a percent, not money.
MONEY_TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "expenses": ("price", "price_sgd"),
    "recurring_expenses": ("ori_price", "price_sgd"),
    "salary": ("amount", "ori_amount"),
    "budgets": ("monthly_amount",),
}

# Marker table written once money is known to be stored as cents. Unlike
# user_version it is ordinary data, so it survives a user_version reset.
_META_TABLE = "schema_meta"
_MONEY_UNIT_KEY = "money_unit"


def _db_file(cur: sqlite3.Cursor) -> str:
    """Return the main DB file path (or ':memory:') for error messages."""
    for _seq, name, path in cur.execute("PRAGMA database_list").fetchall():
        if name == "main":
            return str(path) or ":memory:"
    return "<unknown>"  # pragma: no cover - "main" is always listed


def _add_column_if_missing(
    cur: sqlite3.Cursor, table: str, column: str, decl: str
) -> None:
    columns = {row[1] for row in cur.execute(f"PRAGMA table_info({table})")}
    if column not in columns:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def _migrate_salary_currency(cur: sqlite3.Cursor) -> None:
    """v1: add salary.ori_amount / salary.currency (skips columns that exist).

    Idempotent so a file whose user_version was reset to 0 does not fail with
    "duplicate column name" before the cents guard (v2) gets to look at it.
    """
    _add_column_if_missing(cur, "salary", "ori_amount", "REAL")
    _add_column_if_missing(cur, "salary", "currency", "TEXT")


def _migrate_salary_employer(cur: sqlite3.Cursor) -> None:
    """v6: add salary.employer, where a salary comes from (idempotent).

    Existing rows keep NULL; the Income page shows that as blank.
    """
    _add_column_if_missing(cur, "salary", "employer", "TEXT")


@dataclass
class _TableMoneyProfile:
    """Counts of non-NULL money values in one table, by storage shape."""

    table: str
    integer_typed: int = 0  # typeof() = 'integer'
    real_integral: int = 0  # typeof() = 'real', no fractional part (e.g. 30.0)
    real_fractional: int = 0  # typeof() = 'real' with a fractional part
    other: int = 0  # 'text' / 'blob': not a number at all
    columns: list[str] = field(default_factory=list)


def _profile_money(cur: sqlite3.Cursor, table: str) -> _TableMoneyProfile:
    profile = _TableMoneyProfile(table)
    present = {row[1] for row in cur.execute(f"PRAGMA table_info({table})")}
    for col in MONEY_TABLE_COLUMNS[table]:
        if col not in present:
            continue
        profile.columns.append(col)
        is_real = f"typeof({col}) = 'real'"
        whole = f"{col} = CAST({col} AS INTEGER)"
        integer_typed, real_integral, real_fractional, other = cur.execute(
            "SELECT "
            f"COALESCE(SUM(typeof({col}) = 'integer'), 0), "
            f"COALESCE(SUM({is_real} AND {whole}), 0), "
            f"COALESCE(SUM({is_real} AND NOT ({whole})), 0), "
            f"COALESCE(SUM(typeof({col}) IN ('text', 'blob')), 0) "
            f"FROM {table}"
        ).fetchone()
        profile.integer_typed += integer_typed
        profile.real_integral += real_integral
        profile.real_fractional += real_fractional
        profile.other += other
    return profile


def _cents_marker_present(cur: sqlite3.Cursor) -> bool:
    exists = cur.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (_META_TABLE,),
    ).fetchone()
    if not exists:
        return False
    row = cur.execute(
        f"SELECT value FROM {_META_TABLE} WHERE key = ?", (_MONEY_UNIT_KEY,)
    ).fetchone()
    return row is not None and row[0] == "cents"


def _migrate_money_to_cents(cur: sqlite3.Cursor) -> None:
    """v2: convert legacy REAL dollar money to integer cents (x100), guarded.

    Only runs when user_version says v2 is pending (the runner's fast path
    skips every scan at head). Since user_version alone can lie, the data is
    classified first. Signals, strongest first:

    * ``typeof()`` per value. The money columns are declared ``REAL`` (the
      frozen CREATE TABLE never changed), and REAL affinity stores *every*
      number as 'real' -- including cents written by the current code
      (``1234`` reads back as ``1234.0``). So 'real' alone says nothing about
      the unit. An 'integer'-typed value can only come from a column without
      REAL affinity (a table rebuilt by an external tool), and since cents are
      the only integral-by-construction unit it is read as cents.
    * A fractional part (``12.34``) can only be dollars: cents are integral.
    * The ``schema_meta`` ``money_unit = 'cents'`` marker, written by v3 (and
      so present in every file that has been at head since). It is plain table
      data, so it survives a user_version reset / restored header.

    Decision, over all money columns of all tables:

    * text/blob values -> refuse (not money in either unit).
    * integer-typed values alongside any REAL values -> refuse: no single
      unit explains it.
    * fractional reals while the cents marker is present -> refuse.
    * cents evidence only -> already cents: skip the x100, log a WARNING; the
      runner still bumps user_version.
    * otherwise (only REAL values, integral like 30.0 and/or fractional, no
      marker) -> legacy dollars: convert as before. Whole-dollar legacy
      amounts look exactly like this, which is why integrality alone is not
      treated as "already cents".
    * all tables empty -> nothing to convert either way.

    Known limit: a file that reached v2 *before* v3 existed (so it has no
    marker) and then had its user_version reset, with only whole-number money,
    is indistinguishable from whole-dollar legacy data and is converted again.
    v3 closes that window for every file opened by this version onward.

    Raising rolls back the whole migration transaction (data and
    user_version), so the file is left untouched.
    """
    db_file = _db_file(cur)
    profiles = [_profile_money(cur, table) for table in MONEY_TABLE_COLUMNS]

    non_numeric = [p.table for p in profiles if p.other]
    if non_numeric:
        raise MigrationSafetyError(
            f"{db_file}: refusing cents migration: non-numeric money values in "
            f"table(s) {', '.join(non_numeric)}. Restore this file from a backup "
            "or fix those rows, then restart."
        )

    marker = _cents_marker_present(cur)
    dollar_tables = [p.table for p in profiles if p.real_fractional]
    integer_tables = [p.table for p in profiles if p.integer_typed]
    real_tables = [p.table for p in profiles if p.real_fractional or p.real_integral]
    if integer_tables and real_tables:
        # Only a column without REAL affinity can hold integer-typed values;
        # there, cents arrive as integers and legacy (pandas/float) dollars as
        # reals, so a mix of both cannot be attributed to one unit.
        raise MigrationSafetyError(
            f"{db_file}: refusing cents migration: integer-typed money in "
            f"table(s) {', '.join(integer_tables)} alongside REAL money in "
            f"table(s) {', '.join(real_tables)}; the unit cannot be determined. "
            "Restore this file from a backup."
        )
    if dollar_tables and marker:
        raise MigrationSafetyError(
            f"{db_file}: refusing cents migration: fractional (dollar) values in "
            f"table(s) {', '.join(dollar_tables)} contradict the schema_meta "
            "money_unit=cents marker. The file mixes units (or its user_version "
            "was edited); restore it from a backup instead of letting the app "
            "guess."
        )

    if marker or integer_tables:
        logger.warning(
            "%s: user_version is below 2 but money already looks like integer "
            "cents (%s); skipping the x100 conversion and only bumping "
            "user_version. Was this file restored or its user_version reset?",
            db_file,
            "schema_meta marker" if marker else f"tables {', '.join(integer_tables)}",
        )
        return

    for profile in profiles:
        if not profile.columns:  # table absent (only in hand-built test DBs)
            continue
        assignments = ", ".join(
            f"{col} = CAST(ROUND({col} * 100) AS INTEGER)" for col in profile.columns
        )
        cur.execute(f"UPDATE {profile.table} SET {assignments}")


# Tables whose rows are soft-deleted (``deleted_at`` set) instead of removed.
SOFT_DELETE_TABLES: tuple[str, ...] = ("expenses", "recurring_expenses", "budgets")


def _migrate_soft_delete(cur: sqlite3.Cursor) -> None:
    """v4: add ``deleted_at TEXT`` (NULL = live) to the soft-deletable tables.

    Idempotent (skips a column that exists) so a reset user_version re-runs it
    harmlessly. Tables that do not exist (only in hand-built test DBs) are
    skipped. Existing rows get NULL, i.e. stay live.
    """
    tables = {
        row[0]
        for row in cur.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    for table in SOFT_DELETE_TABLES:
        if table in tables:
            _add_column_if_missing(cur, table, "deleted_at", "TEXT")


# The fixed category list (v5). Forms offer only these; an admin edits the list.
CATEGORY_TABLE = "categories"
# Tables whose ``category`` column names a category.
CATEGORY_TABLES: tuple[str, ...] = ("expenses", "recurring_expenses", "budgets")
# Seeded only into a database with no categorised rows (a fresh install).
DEFAULT_CATEGORIES: tuple[str, ...] = (
    "Bills",
    "Entertainment",
    "Food",
    "Health",
    "Other",
    "Personal",
    "Shopping",
    "Transport",
)


def sync_categories(cur: sqlite3.Cursor) -> None:
    """Add every category used by a row (live or deleted) to the category list.

    Names are trimmed; the list is case-insensitive (``COLLATE NOCASE``), so
    ``food`` and ``Food`` become one entry (the first seen). Tables that do not
    exist (hand-built test DBs) are skipped.
    """
    tables = {
        row[0]
        for row in cur.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    for table in CATEGORY_TABLES:
        if table in tables:
            cur.execute(
                f"INSERT OR IGNORE INTO {CATEGORY_TABLE} (name) "
                f"SELECT DISTINCT TRIM(category) FROM {table} "
                "WHERE TRIM(COALESCE(category, '')) <> '' ORDER BY 1"
            )


def seed_categories(cur: sqlite3.Cursor) -> None:
    """v5: the ``categories`` list, seeded from the categories rows already use.

    A database with no categorised rows (a fresh install) gets
    :data:`DEFAULT_CATEGORIES` instead. Idempotent.
    """
    cur.execute(
        f"CREATE TABLE IF NOT EXISTS {CATEGORY_TABLE} ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "name TEXT NOT NULL UNIQUE COLLATE NOCASE)"
    )
    sync_categories(cur)
    if cur.execute(f"SELECT COUNT(*) FROM {CATEGORY_TABLE}").fetchone()[0] == 0:
        cur.executemany(
            f"INSERT OR IGNORE INTO {CATEGORY_TABLE} (name) VALUES (?)",
            [(name,) for name in DEFAULT_CATEGORIES],
        )


_RECURRING_UNIT_KEY = "recurring_ori_price_unit"


def _migrate_recurring_to_monthly(cur: sqlite3.Cursor) -> None:
    """v7: ``recurring_expenses.ori_price`` becomes the amount *per month*.

    Rows with an end date used to hold the total over the row's (inclusive)
    months; open-ended rows were monthly already. ``price_sgd`` has always been
    monthly, so it is left alone. Dividing twice would corrupt the amounts, so
    a ``schema_meta`` marker makes a re-run (reset user_version) a no-op.
    """
    if cur.execute(
        f"SELECT 1 FROM {_META_TABLE} WHERE key = ?", (_RECURRING_UNIT_KEY,)
    ).fetchone():
        return
    if cur.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' "
        "AND name = 'recurring_expenses'"
    ).fetchone():
        months = (
            "MAX(1, (CAST(substr(end_date, 1, 4) AS INTEGER)"
            " - CAST(substr(start_date, 1, 4) AS INTEGER)) * 12"
            " + CAST(substr(end_date, 6, 2) AS INTEGER)"
            " - CAST(substr(start_date, 6, 2) AS INTEGER) + 1)"
        )
        cur.execute(
            "UPDATE recurring_expenses SET ori_price = "
            f"CAST(ROUND(ori_price * 1.0 / {months}) AS INTEGER) "
            "WHERE COALESCE(end_date, '') <> '' AND COALESCE(start_date, '') <> '' "
            "AND ori_price IS NOT NULL"
        )
    cur.execute(
        f"INSERT INTO {_META_TABLE} (key, value) VALUES (?, 'monthly')",
        (_RECURRING_UNIT_KEY,),
    )


# Each entry: (target_version, step). target_version must be > all preceding
# entries. A str step may contain multiple semicolon-separated statements.
MIGRATIONS: list[tuple[int, MigrationStep]] = [
    (1, _migrate_salary_currency),
    # Money is now stored as integer cents (guarded; see the function).
    (2, _migrate_money_to_cents),
    (
        # Record the money unit as data so a later user_version reset cannot
        # make v2 multiply cents again.
        3,
        f"CREATE TABLE IF NOT EXISTS {_META_TABLE} "
        "(key TEXT PRIMARY KEY, value TEXT NOT NULL);"
        f"INSERT OR REPLACE INTO {_META_TABLE} (key, value) "
        f"VALUES ('{_MONEY_UNIT_KEY}', 'cents')",
    ),
    # Soft delete ("undo" / "Recently deleted"): deleted_at on expenses,
    # recurring_expenses and budgets.
    (4, _migrate_soft_delete),
    # The fixed category list behind the category drop-downs.
    (5, seed_categories),
    # Who pays a salary (Income page).
    (6, _migrate_salary_employer),
    # Recurring costs are entered and stored per month (guarded).
    (7, _migrate_recurring_to_monthly),
]


def apply_migrations(conn: sqlite3.Connection) -> None:
    """Apply any pending migrations to conn, then bump PRAGMA user_version.

    Uses BEGIN IMMEDIATE so concurrent first-opens of the same DB file
    serialize on the write lock. The version check inside the transaction
    prevents double-application even under a race. Any failure (including
    :class:`MigrationSafetyError`) rolls back every step of this run.

    No-ops immediately when MIGRATIONS is empty or the DB is already at head:
    the fast path does no data scan.
    """
    if not MIGRATIONS:
        return
    cur = conn.cursor()
    # Fast path: a plain read avoids taking a write lock on every connection
    # open once the DB is already at the head version (the common case).
    head = MIGRATIONS[-1][0]
    if cur.execute("PRAGMA user_version").fetchone()[0] >= head:
        return
    cur.execute("BEGIN IMMEDIATE")
    try:
        current = cur.execute("PRAGMA user_version").fetchone()[0]
        for target, step in MIGRATIONS:
            if target > current:
                if isinstance(step, str):
                    for stmt in (s.strip() for s in step.split(";") if s.strip()):
                        cur.execute(stmt)
                else:
                    step(cur)
                cur.execute(f"PRAGMA user_version = {target}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
