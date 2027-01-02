"""One-time merge of legacy per-year ``expenses_{year}.db`` files into ``finance.db``.

Runs when ``finance.db`` does not exist and at least one legacy file does
(:func:`merge_legacy_databases`, called by :func:`setup.setup_db.ensure_database`
at startup and before any DB access). Steps, all under an exclusive lock:

1. **Backup.** Each legacy file is copied with SQLite's online backup API into
   ``backup-premerge-<timestamp>/`` (built as ``….partial`` and renamed when
   the merge succeeds). The legacy files themselves are only ever *read*
   (read-only connections) until step 5.
2. **Bring to head.** Each backup is copied again into a scratch directory and
   that copy is migrated to the current schema head with the normal migration
   runner. A refusal (:class:`setup.migrations.MigrationSafetyError`, e.g. the
   cents guard) aborts the whole merge.
3. **Copy.** Rows go into ``finance.db.merging``, a new database at the
   schema head (with the cents marker). Primary keys are reassigned (they
   collide across year files; no table references another's id). Budgets get
   an explicit ``year`` column filled from the file's year. The alert log is
   keyed by ``(category, period)`` and is de-duplicated.
4. **Verify.** Per legacy year and table: row counts, the SUM of every money
   column, and the rows themselves (``EXCEPT`` both ways) must match between
   the migrated source and the new rows, and ``PRAGMA integrity_check`` must
   pass. Any difference aborts.
5. **Publish.** ``finance.db.merging`` is fsynced and atomically renamed to
   ``finance.db``; then each legacy file (and its ``-wal``/``-shm``) is renamed
   to ``expenses_{year}.db.migrated`` so it is never merged again.

Crash safety: before the rename in step 5 nothing the app reads has changed
(legacy files untouched, ``finance.db`` absent), so the next start simply
merges again (leftover scratch/partial files are removed first). After the
rename ``finance.db`` is complete; legacy files not yet renamed are ignored
(and reported) because ``finance.db`` exists.

On any failure the scratch files, the partial backup and the temp database are
removed and :class:`LegacyMergeError` (or the migration's own
:class:`~setup.migrations.MigrationSafetyError`) is raised; both subclass
:class:`sqlite3.DatabaseError`.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from setup.migrations import (
    CATEGORY_TABLE,
    MONEY_TABLE_COLUMNS,
    MigrationSafetyError,
    apply_migrations,
    seed_categories,
)
from setup.setup_db import DB_FILENAME, _create_schema
from setup.setup_db import _schema_head as schema_head

logger = logging.getLogger(__name__)

LEGACY_PATTERN = re.compile(r"^expenses_(\d{4})\.db$")
MIGRATED_SUFFIX = ".migrated"
TEMP_SUFFIX = ".merging"
LOCK_SUFFIX = ".merge-lock"
BACKUP_PREFIX = "backup-premerge-"
PARTIAL_SUFFIX = ".partial"
WORK_PREFIX = ".merge-work-"
SIDECARS = ("-wal", "-shm", "-journal")

# How long a second process waits for a running merge before giving up.
LOCK_TIMEOUT_MS = 120_000

# Columns copied per table (id excluded: reassigned). budgets also gets the
# file's year; budget_alert_log is de-duplicated on (category, period).
# deleted_at (soft delete, migration v4) is added to the scratch copy by
# _bring_to_head; legacy files never set it, so merged rows are live (NULL).
COPY_COLUMNS: dict[str, tuple[str, ...]] = {
    "expenses": (
        "date",
        "category",
        "item",
        "location",
        "price",
        "currency",
        "price_sgd",
        "deleted_at",
    ),
    "recurring_expenses": (
        "start_date",
        "end_date",
        "category",
        "item",
        "location",
        "ori_price",
        "currency",
        "price_sgd",
        "deleted_at",
    ),
    "salary": (
        "start_date",
        "end_date",
        "amount",
        "ori_amount",
        "currency",
        "employer",
    ),
    "budgets": ("category", "monthly_amount", "deleted_at"),
    "budget_alert_log": ("category", "period", "threshold", "sent_at"),
}

# Tables a legacy file may hold that are not copied.
# ``categories`` is rebuilt from the merged rows instead (see _build).
_NOT_COPIED = {"sqlite_sequence", "schema_meta", CATEGORY_TABLE}


class LegacyMergeError(sqlite3.DatabaseError):
    """The merge could not be completed; the legacy files were left as they were."""


@dataclass
class MergeReport:
    """What a completed merge did (for logging and tests)."""

    database: Path
    backup_dir: Path
    # year -> table -> rows copied
    rows: dict[int, dict[str, int]] = field(default_factory=dict)
    # year -> number of expenses whose date is in another year
    misfiled: dict[int, int] = field(default_factory=dict)


def legacy_year(path: Path) -> int | None:
    """Return the year of an ``expenses_{year}.db`` file name, else None."""
    match = LEGACY_PATTERN.match(path.name)
    return int(match.group(1)) if match else None


def legacy_files(data_dir: Path) -> list[Path]:
    """Return the legacy per-year DB files in ``data_dir``, oldest year first."""
    found = [
        p for p in data_dir.glob("expenses_*.db") if p.is_file() and legacy_year(p)
    ]
    return sorted(found, key=lambda p: legacy_year(p) or 0)


def create_legacy_schema(conn: sqlite3.Connection) -> None:
    """Create the frozen per-year tables (as old versions did) if absent.

    Used to bring a legacy file to the schema head before merging: very old
    files may lack tables that were added later.
    """
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, category TEXT,
            item TEXT, location TEXT, price REAL, currency TEXT, price_sgd REAL);
        CREATE TABLE IF NOT EXISTS recurring_expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT, start_date TEXT, end_date TEXT,
            category TEXT, item TEXT, location TEXT, ori_price REAL,
            currency TEXT, price_sgd REAL);
        CREATE TABLE IF NOT EXISTS salary (
            id INTEGER PRIMARY KEY AUTOINCREMENT, start_date TEXT, end_date TEXT,
            amount REAL);
        CREATE TABLE IF NOT EXISTS budgets (
            id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT UNIQUE NOT NULL,
            monthly_amount REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS budget_alert_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL,
            period TEXT NOT NULL, threshold REAL NOT NULL, sent_at TEXT NOT NULL,
            UNIQUE(category, period));
        """
    )
    conn.commit()


def _remove(path: Path) -> None:
    """Delete a file or directory tree if present."""
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _remove_db(path: Path) -> None:
    """Delete a database file and its sidecars."""
    for suffix in ("", *SIDECARS):
        _remove(path.with_name(path.name + suffix))


def _fsync_file(path: Path) -> None:
    # Windows flushes only a writable file; POSIX opens a directory only read-only.
    fd = os.open(path, os.O_RDONLY if path.is_dir() else os.O_RDWR)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _fsync_dir(path: Path) -> None:
    """Persist a rename (POSIX only; Windows cannot open directories)."""
    if os.name != "posix":  # pragma: no cover - exercised on Windows only
        return
    _fsync_file(path)


@contextmanager
def _merge_lock(data_dir: Path) -> Iterator[None]:
    """Hold an exclusive lock on ``finance.db.merge-lock`` for the merge.

    The lock is an SQLite ``BEGIN EXCLUSIVE`` on a dedicated scratch database,
    so it works across processes on every platform and is released by the OS
    if the holder dies. A second process waits (up to LOCK_TIMEOUT_MS) and
    then re-checks whether the merge is still needed.
    """
    lock_path = data_dir / (DB_FILENAME + LOCK_SUFFIX)
    conn = sqlite3.connect(str(lock_path), isolation_level=None)
    try:
        conn.execute(f"PRAGMA busy_timeout = {LOCK_TIMEOUT_MS}")
        try:
            conn.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            raise LegacyMergeError(
                f"Timed out waiting for another process to finish merging the "
                f"legacy DB files in {data_dir} ({exc})."
            ) from exc
        try:
            yield
        finally:
            conn.execute("ROLLBACK")
    finally:
        conn.close()


def _snapshot(source: Path, dest: Path, read_only: bool) -> None:
    """Copy ``source`` to ``dest`` with the online backup API (consistent copy)."""
    if read_only:
        src = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    else:
        src = sqlite3.connect(str(source))
    with closing(src), closing(sqlite3.connect(str(dest))) as dst:
        src.execute("PRAGMA busy_timeout = 5000")
        src.backup(dst)
        # A single self-contained file (no -wal) for the backup folder.
        dst.execute("PRAGMA journal_mode = DELETE")


def _bring_to_head(work: Path, original: Path) -> None:
    """Migrate the scratch copy ``work`` of ``original`` to the schema head."""
    with closing(sqlite3.connect(str(work))) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > schema_head():
            raise LegacyMergeError(
                f"{original}: user_version {version} is newer than this app "
                f"supports ({schema_head()}); it was written by a newer version. "
                "Upgrade the app instead."
            )
        create_legacy_schema(conn)
        try:
            apply_migrations(conn)
        except MigrationSafetyError as exc:
            detail = str(exc).replace(str(work), original.name)
            raise MigrationSafetyError(
                f"{original}: cannot merge this legacy file: {detail}"
            ) from exc
        for table, columns in COPY_COLUMNS.items():
            present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            extra = present - set(columns) - {"id"}
            if extra:
                logger.warning(
                    "%s: column(s) %s of table %s are not used by the app and "
                    "are not merged (they remain in the backup).",
                    original.name,
                    ", ".join(sorted(extra)),
                    table,
                )
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        unknown = tables - set(COPY_COLUMNS) - _NOT_COPIED
        if unknown:
            logger.warning(
                "%s: table(s) %s are not used by the app and are not merged "
                "(they remain in the backup).",
                original.name,
                ", ".join(sorted(unknown)),
            )


def _max_id(conn: sqlite3.Connection, table: str) -> int:
    value = conn.execute(f"SELECT MAX(id) FROM main.{table}").fetchone()[0]
    return int(value or 0)


def _copy_year(conn: sqlite3.Connection, year: int) -> dict[str, tuple[int, int]]:
    """Copy the attached ``src`` file's rows; return each table's new id range."""
    ranges: dict[str, tuple[int, int]] = {}
    for table, columns in COPY_COLUMNS.items():
        cols = ", ".join(columns)
        before = _max_id(conn, table)
        if table == "budgets":
            conn.execute(
                f"INSERT INTO main.budgets (year, {cols}) "
                f"SELECT ?, {cols} FROM src.budgets ORDER BY id",
                (year,),
            )
        elif table == "budget_alert_log":
            conn.execute(
                f"INSERT OR IGNORE INTO main.{table} ({cols}) "
                f"SELECT {cols} FROM src.{table} ORDER BY id"
            )
        else:
            conn.execute(
                f"INSERT INTO main.{table} ({cols}) "
                f"SELECT {cols} FROM src.{table} ORDER BY id"
            )
        ranges[table] = (before + 1, _max_id(conn, table))
    return ranges


def _verify_year(
    conn: sqlite3.Connection,
    year: int,
    source: Path,
    ranges: dict[str, tuple[int, int]],
) -> dict[str, int]:
    """Check the copied rows of one legacy year; return row counts per table."""
    counts: dict[str, int] = {}
    for table, columns in COPY_COLUMNS.items():
        cols = ", ".join(columns)
        if table == "budget_alert_log":
            # De-duplicated across years: every source key must be present.
            missing = conn.execute(
                "SELECT COUNT(*) FROM (SELECT category, period "
                "FROM src.budget_alert_log "
                "EXCEPT SELECT category, period FROM main.budget_alert_log)"
            ).fetchone()[0]
            if missing:
                raise LegacyMergeError(
                    f"{source}: {missing} budget_alert_log row(s) missing after copy."
                )
            counts[table] = conn.execute(
                "SELECT COUNT(*) FROM src.budget_alert_log"
            ).fetchone()[0]
            continue
        if table == "budgets":
            dest_where = "year = ?"
            dest_params: tuple[int, ...] = (year,)
        else:
            lo, hi = ranges[table]
            dest_where, dest_params = "id BETWEEN ? AND ?", (lo, hi)
        money = MONEY_TABLE_COLUMNS.get(table, ())
        aggregates = ", ".join(["COUNT(*)", *(f"SUM({c})" for c in money)])
        src_stats = conn.execute(f"SELECT {aggregates} FROM src.{table}").fetchone()
        dest_stats = conn.execute(
            f"SELECT {aggregates} FROM main.{table} WHERE {dest_where}", dest_params
        ).fetchone()
        if tuple(src_stats) != tuple(dest_stats):
            raise LegacyMergeError(
                f"{source}: verification failed for table {table}: source "
                f"(count, money sums) {tuple(src_stats)} != merged {tuple(dest_stats)}."
            )
        dest_rows = f"SELECT {cols} FROM main.{table} WHERE {dest_where}"
        for first, second, params in (
            (f"SELECT {cols} FROM src.{table}", dest_rows, dest_params),
            (dest_rows, f"SELECT {cols} FROM src.{table}", dest_params),
        ):
            differing = conn.execute(
                f"SELECT COUNT(*) FROM ({first} EXCEPT {second})", params
            ).fetchone()[0]
            if differing:
                raise LegacyMergeError(
                    f"{source}: verification failed for table {table}: "
                    f"{differing} row(s) differ after copy."
                )
        counts[table] = int(src_stats[0])
    return counts


def _before_publish(temp_db: Path) -> None:
    """Hook between verification and the atomic rename (tests inject crashes)."""


def _retire_legacy(path: Path) -> None:
    """Rename a merged legacy file (and sidecars) to ``*.migrated``."""
    target = path.with_name(path.name + MIGRATED_SUFFIX)
    if target.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = path.with_name(f"{path.name}{MIGRATED_SUFFIX}-{stamp}")
    for suffix in SIDECARS:
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists():
            os.replace(sidecar, target.with_name(target.name + suffix))
    os.replace(path, target)


def _cleanup_leftovers(data_dir: Path, temp_db: Path) -> None:
    """Remove scratch files a crashed earlier merge left behind."""
    _remove_db(temp_db)
    for leftover in data_dir.glob(WORK_PREFIX + "*"):
        logger.info("Removing leftover merge scratch directory %s", leftover)
        _remove(leftover)
    for leftover in data_dir.glob(BACKUP_PREFIX + "*" + PARTIAL_SUFFIX):
        logger.info("Removing incomplete pre-merge backup %s", leftover)
        _remove(leftover)


def _unique_dir(base: Path) -> Path:
    candidate, n = base, 1
    while (
        candidate.exists()
        or candidate.with_name(candidate.name + PARTIAL_SUFFIX).exists()
    ):
        n += 1
        candidate = base.with_name(f"{base.name}-{n}")
    return candidate


def merge_legacy_databases(data_dir: Path) -> MergeReport | None:
    """Merge ``expenses_*.db`` in ``data_dir`` into ``finance.db`` (see module doc).

    Returns None when there is nothing to do (``finance.db`` exists, or there
    are no legacy files). Raises :class:`LegacyMergeError` or
    :class:`~setup.migrations.MigrationSafetyError` on failure, with the
    legacy files untouched and no ``finance.db`` created.
    """
    target = data_dir / DB_FILENAME
    if target.exists() or not legacy_files(data_dir):
        return None
    with _merge_lock(data_dir):
        sources = legacy_files(data_dir)
        if target.exists() or not sources:
            return None  # another process finished the merge while we waited
        return _merge_locked(data_dir, target, sources)


def _merge_locked(data_dir: Path, target: Path, sources: list[Path]) -> MergeReport:
    temp_db = data_dir / (DB_FILENAME + TEMP_SUFFIX)
    _cleanup_leftovers(data_dir, temp_db)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = _unique_dir(data_dir / f"{BACKUP_PREFIX}{stamp}")
    partial = backup_dir.with_name(backup_dir.name + PARTIAL_SUFFIX)
    work_dir = data_dir / f"{WORK_PREFIX}{stamp}"
    logger.info(
        "Merging %d legacy per-year DB file(s) (%s) into %s; backing them up to %s",
        len(sources),
        ", ".join(p.name for p in sources),
        target,
        backup_dir,
    )
    report = MergeReport(database=target, backup_dir=backup_dir)
    try:
        partial.mkdir()
        work_dir.mkdir()
        works: list[tuple[int, Path, Path]] = []
        for source in sources:
            year = legacy_year(source)
            assert year is not None
            backup = partial / source.name
            work = work_dir / source.name
            try:
                _snapshot(source, backup, read_only=True)
                _snapshot(backup, work, read_only=False)
            except sqlite3.DatabaseError as exc:
                raise LegacyMergeError(
                    f"{source}: cannot read this legacy file ({exc}). Restore it "
                    "from a backup or move it out of the data directory."
                ) from exc
            _bring_to_head(work, source)
            works.append((year, source, work))

        _build(temp_db, works, report)
        _before_publish(temp_db)

        if target.exists():  # pragma: no cover - guarded by the lock
            raise LegacyMergeError(f"{target} appeared during the merge; aborting.")
        for suffix in SIDECARS:
            # A -wal/-shm left by a deleted finance.db must not be applied to
            # the new file.
            _remove(target.with_name(target.name + suffix))
        os.replace(partial, backup_dir)
        os.replace(temp_db, target)
        _fsync_dir(data_dir)
    except BaseException:
        _remove_db(temp_db)
        _remove(work_dir)
        _remove(partial)
        raise

    _remove(work_dir)
    # Built in rollback-journal mode; switch to WAL like get_db() does (it would
    # otherwise stay in rollback mode until the first write of a process).
    try:
        with closing(sqlite3.connect(str(target))) as conn:
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA journal_mode = WAL")
    except sqlite3.Error:  # pragma: no cover - get_db() sets it on first write
        logger.warning("Could not switch %s to WAL mode yet", target, exc_info=True)
    for source in sources:
        try:
            _retire_legacy(source)
        except OSError:
            logger.exception(
                "Merged %s but could not rename it to *%s; it is ignored because "
                "%s exists.",
                source,
                MIGRATED_SUFFIX,
                DB_FILENAME,
            )
    _write_readme(backup_dir, sources)
    _log_summary(report)
    return report


def _build(
    temp_db: Path, works: list[tuple[int, Path, Path]], report: MergeReport
) -> None:
    """Create ``temp_db`` at the schema head, copy every year in, verify it."""
    with closing(sqlite3.connect(str(temp_db))) as conn:
        # Rollback-journal mode: one self-contained file to rename into place.
        conn.execute("PRAGMA journal_mode = DELETE")
        _create_schema(conn)
        apply_migrations(conn)
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version != schema_head():  # pragma: no cover - defensive
            raise LegacyMergeError("new database did not reach the schema head")
        for year, source, work in works:
            conn.execute("ATTACH DATABASE ? AS src", (str(work),))
            try:
                conn.execute("BEGIN EXCLUSIVE")
                ranges = _copy_year(conn, year)
                report.rows[year] = _verify_year(conn, year, source, ranges)
                report.misfiled[year] = conn.execute(
                    "SELECT COUNT(*) FROM src.expenses WHERE substr(date, 1, 4) <> ?",
                    (str(year),),
                ).fetchone()[0]
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            finally:
                conn.execute("DETACH DATABASE src")
        # The new file was seeded with the defaults (it had no rows yet); the
        # category list is the merged data's own categories (defaults if none).
        with conn:
            conn.execute(f"DELETE FROM {CATEGORY_TABLE}")
            seed_categories(conn.cursor())
        check = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":  # pragma: no cover - defensive
            raise LegacyMergeError(f"merged database failed integrity_check: {check}")
        marker = conn.execute(
            "SELECT value FROM schema_meta WHERE key = 'money_unit'"
        ).fetchone()
        if marker != ("cents",):  # pragma: no cover - defensive
            raise LegacyMergeError("merged database is missing the cents marker")
    _fsync_file(temp_db)


def _write_readme(backup_dir: Path, sources: list[Path]) -> None:
    """Leave restore instructions next to the backups (best effort)."""
    text = (
        "Pre-merge backup of the per-year databases, taken with SQLite's online\n"
        f"backup API on {datetime.now().isoformat(timespec='seconds')} before they\n"
        f"were merged into {DB_FILENAME}.\n\n"
        "Files: " + ", ".join(p.name for p in sources) + "\n\n"
        "To roll back: stop the app; delete finance.db, finance.db-wal and\n"
        "finance.db-shm; copy these expenses_YYYY.db files back into the data\n"
        "directory; run the previous app version. (Starting this version again\n"
        "with the files back in place merges them again.)\n"
    )
    try:
        (backup_dir / "README.txt").write_text(text, encoding="utf-8")
    except OSError:  # pragma: no cover - backups themselves are already safe
        logger.exception("Could not write %s/README.txt", backup_dir)


def _log_summary(report: MergeReport) -> None:
    for year, counts in sorted(report.rows.items()):
        logger.info(
            "Merged %d: %s%s",
            year,
            ", ".join(f"{table}={n}" for table, n in counts.items()),
            (
                f" ({report.misfiled[year]} expense(s) dated outside {year} are now "
                "listed under their own year)"
                if report.misfiled.get(year)
                else ""
            ),
        )
    logger.info(
        "Legacy merge complete: %s created; backups in %s; legacy files renamed "
        "to *%s.",
        report.database,
        report.backup_dir,
        MIGRATED_SUFFIX,
    )
