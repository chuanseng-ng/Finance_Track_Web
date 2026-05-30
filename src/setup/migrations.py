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
    (
        # Money is now stored as integer cents. Convert legacy dollar rows in
        # place (x100); NULL money (e.g. legacy salary.ori_amount) stays NULL.
        # budget_alert_log.threshold is a percentage and is intentionally left.
        2,
        "UPDATE expenses SET "
        "price = CAST(ROUND(price * 100) AS INTEGER), "
        "price_sgd = CAST(ROUND(price_sgd * 100) AS INTEGER);"
        "UPDATE recurring_expenses SET "
        "ori_price = CAST(ROUND(ori_price * 100) AS INTEGER), "
        "price_sgd = CAST(ROUND(price_sgd * 100) AS INTEGER);"
        "UPDATE salary SET "
        "amount = CAST(ROUND(amount * 100) AS INTEGER), "
        "ori_amount = CAST(ROUND(ori_amount * 100) AS INTEGER);"
        "UPDATE budgets SET "
        "monthly_amount = CAST(ROUND(monthly_amount * 100) AS INTEGER)",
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
    # Fast path: a plain read avoids taking a write lock on every connection
    # open once the DB is already at the head version (the common case).
    head = MIGRATIONS[-1][0]
    if cur.execute("PRAGMA user_version").fetchone()[0] >= head:
        return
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
