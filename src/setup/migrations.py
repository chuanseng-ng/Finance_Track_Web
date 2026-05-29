"""Forward-only schema-migration runner for per-year SQLite DB files.

To add a migration, append a (target_version, sql) tuple to MIGRATIONS.
Never edit or remove past entries — version numbers must be monotonically
increasing. Multiple semicolon-separated statements are supported in sql.
"""

import sqlite3

# Each entry: (target_version: int, sql: str).
# target_version must be > all preceding entries.
# sql may contain multiple semicolon-separated statements.
MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        "ALTER TABLE salary ADD COLUMN ori_amount REAL;"
        "ALTER TABLE salary ADD COLUMN currency TEXT",
    ),
]


def apply_migrations(conn: sqlite3.Connection) -> None:
    """Apply any pending migrations to conn, then bump PRAGMA user_version.

    Uses BEGIN IMMEDIATE so concurrent first-opens of the same DB file
    serialize on the write lock. The version check inside the transaction
    prevents double-application even under a race.

    No-ops immediately when MIGRATIONS is empty.
    """
    if not MIGRATIONS:
        return
    cur = conn.cursor()
    cur.execute("BEGIN IMMEDIATE")
    try:
        current = cur.execute("PRAGMA user_version").fetchone()[0]
        for target, sql in MIGRATIONS:
            if target > current:
                for stmt in (s.strip() for s in sql.split(";") if s.strip()):
                    cur.execute(stmt)
                cur.execute(f"PRAGMA user_version = {target}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
