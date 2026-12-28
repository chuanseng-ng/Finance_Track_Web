"""Tests for the one-time merge of legacy expenses_{year}.db files (finance.db)."""

import hashlib
import logging
import sqlite3
import threading
from contextlib import closing

import pytest

from setup import legacy_merge, setup_db
from setup.legacy_merge import (
    LegacyMergeError,
    create_legacy_schema,
    legacy_files,
    merge_legacy_databases,
)
from setup.migrations import (
    DEFAULT_CATEGORIES,
    MIGRATIONS,
    MigrationSafetyError,
    apply_migrations,
)

HEAD = MIGRATIONS[-1][0]


def make_legacy(data_dir, year, *, migrate=True, **rows):
    """Create expenses_{year}.db the way old versions did and insert ``rows``.

    ``rows`` maps table name -> list of dicts. With ``migrate`` the file is
    brought to the schema head first (so money values are cents); without it
    the file stays at user_version 0 (legacy REAL dollars).
    """
    path = data_dir / f"expenses_{year}.db"
    with closing(sqlite3.connect(str(path))) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        create_legacy_schema(conn)
        if migrate:
            apply_migrations(conn)
        for table, items in rows.items():
            for item in items:
                cols = ", ".join(item)
                marks = ", ".join("?" for _ in item)
                conn.execute(
                    f"INSERT INTO {table} ({cols}) VALUES ({marks})",
                    tuple(item.values()),
                )
        conn.commit()
    return path


def digest(path):
    """Hash a DB file and its WAL content (to prove the data was not touched).

    A read-only connection may leave an empty -wal and a -shm behind (as reads
    by earlier versions did); only WAL *content* would matter.
    """
    h = hashlib.sha256(path.read_bytes())
    wal = path.with_name(path.name + "-wal")
    h.update(wal.read_bytes() if wal.exists() else b"")
    return h.hexdigest()


def exp(date, price, item="Lunch", cat="Food", cur="SGD", sgd=None):
    return {
        "date": date,
        "category": cat,
        "item": item,
        "location": "Cafe",
        "price": price,
        "currency": cur,
        "price_sgd": price if sgd is None else sgd,
    }


def rec(start, end, ori, sgd, item="Phone"):
    return {
        "start_date": start,
        "end_date": end,
        "category": "Bills",
        "item": item,
        "location": "Online",
        "ori_price": ori,
        "currency": "SGD",
        "price_sgd": sgd,
    }


@pytest.fixture
def three_years(tmp_db_dir):
    """Three legacy files whose ids all start at 1 (so they collide)."""
    make_legacy(
        tmp_db_dir,
        2024,
        expenses=[exp("2024-03-01", 1050), exp("2024-12-31", 1)],
        recurring_expenses=[rec("2024-01-01", "", 12000, 1000)],
        salary=[
            {
                "start_date": "2024-01-01",
                "end_date": "2024-12-31",
                "amount": 500000,
                "ori_amount": 500000,
                "currency": "SGD",
            }
        ],
        budgets=[{"category": "Food", "monthly_amount": 30000}],
        budget_alert_log=[
            {
                "category": "Food",
                "period": "2024-03",
                "threshold": 90,
                "sent_at": "2024-03-20T10:00:00",
            }
        ],
    )
    make_legacy(
        tmp_db_dir,
        2025,
        expenses=[
            exp("2025-05-01", 2000, item="Dinner"),
            exp("2025-05-02", 1234, cur="USD", sgd=1666),
            # Misfiled by an old bug: dated 2026 but stored in the 2025 file.
            exp("2026-01-15", 700, item="Misfiled"),
        ],
        recurring_expenses=[rec("2025-02-01", "2025-12-31", 22000, 2000, "Gym")],
        salary=[
            {
                "start_date": "2025-01-01",
                "end_date": "",
                "amount": 600050,
                "ori_amount": 450000,
                "currency": "USD",
            }
        ],
        budgets=[
            {"category": "Food", "monthly_amount": 40000},
            {"category": "Fun", "monthly_amount": 5050},
        ],
    )
    make_legacy(tmp_db_dir, 2026, expenses=[exp("2026-02-01", 99)])
    return tmp_db_dir


def _db(path):
    return closing(sqlite3.connect(str(path)))


def test_merge_combines_years_with_new_ids(three_years, caplog):
    """All rows land in finance.db with fresh ids; money sums are preserved."""
    sources = legacy_files(three_years)
    digests = {p.name: digest(p) for p in sources}
    with caplog.at_level(logging.INFO, logger="setup.legacy_merge"):
        report = merge_legacy_databases(three_years)
    assert report is not None
    assert report.rows[2024]["expenses"] == 2
    assert report.rows[2025]["expenses"] == 3
    assert report.misfiled == {2024: 0, 2025: 1, 2026: 0}
    assert "Legacy merge complete" in caplog.text
    assert "dated outside 2025" in caplog.text

    target = three_years / "finance.db"
    with _db(target) as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM expenses ORDER BY id")]
        assert ids == [1, 2, 3, 4, 5, 6]
        assert conn.execute(
            "SELECT SUM(price), SUM(price_sgd) FROM expenses"
        ).fetchone() == (
            1050 + 1 + 2000 + 1234 + 700 + 99,
            1050 + 1 + 2000 + 1666 + 700 + 99,
        )
        # Integer cents in the new INTEGER columns.
        assert {r[0] for r in conn.execute("SELECT typeof(price) FROM expenses")} == {
            "integer"
        }
        assert conn.execute(
            "SELECT start_date, ori_price, price_sgd FROM recurring_expenses "
            "ORDER BY id"
        ).fetchall() == [("2024-01-01", 12000, 1000), ("2025-02-01", 22000, 2000)]
        assert conn.execute(
            "SELECT start_date, end_date, amount, ori_amount, currency FROM salary "
            "ORDER BY id"
        ).fetchall() == [
            ("2024-01-01", "2024-12-31", 500000, 500000, "SGD"),
            ("2025-01-01", "", 600050, 450000, "USD"),
        ]
        assert conn.execute(
            "SELECT year, category, monthly_amount FROM budgets ORDER BY year, category"
        ).fetchall() == [
            (2024, "Food", 30000),
            (2025, "Food", 40000),
            (2025, "Fun", 5050),
        ]
        assert conn.execute(
            "SELECT category, period FROM budget_alert_log"
        ).fetchall() == [("Food", "2024-03")]
        assert conn.execute("PRAGMA user_version").fetchone()[0] == HEAD
        assert conn.execute(
            "SELECT value FROM schema_meta WHERE key = 'money_unit'"
        ).fetchone() == ("cents",)
        assert conn.execute("PRAGMA journal_mode").fetchone() == ("wal",)

    # Legacy files retired (never globbed again); backups are faithful copies.
    assert legacy_files(three_years) == []
    for name in digests:
        assert (three_years / f"{name}.migrated").is_file()
    backup_dir = report.backup_dir
    assert backup_dir.parent == three_years
    assert backup_dir.name.startswith("backup-premerge-")
    assert sorted(p.name for p in backup_dir.iterdir()) == [
        "README.txt",
        "expenses_2024.db",
        "expenses_2025.db",
        "expenses_2026.db",
    ]
    with _db(backup_dir / "expenses_2025.db") as conn:
        assert conn.execute("SELECT COUNT(*) FROM expenses").fetchone() == (3,)
        assert conn.execute("SELECT id FROM expenses ORDER BY id").fetchall() == [
            (1,),
            (2,),
            (3,),
        ]
    # No scratch left behind.
    leftovers = [
        p.name
        for p in three_years.iterdir()
        if p.name.startswith(".merge-work-")
        or p.name.endswith(".partial")
        or p.name.startswith("finance.db.merging")
    ]
    assert leftovers == []

    # Second start: nothing to do, no second backup.
    assert merge_legacy_databases(three_years) is None
    assert len(list(three_years.glob("backup-premerge-*"))) == 1


def test_merge_converts_pre_cents_dollar_files(tmp_db_dir):
    """A legacy file still in REAL dollars is converted to cents in the merge
    (on a scratch copy: the original stays exactly as it was)."""
    path = make_legacy(
        tmp_db_dir,
        2023,
        migrate=False,
        expenses=[exp("2023-01-02", 12.34), exp("2023-01-03", 30.0)],
        budgets=[{"category": "Food", "monthly_amount": 250.5}],
    )
    report = merge_legacy_databases(tmp_db_dir)
    assert report is not None
    with _db(tmp_db_dir / "finance.db") as conn:
        assert conn.execute("SELECT price FROM expenses ORDER BY id").fetchall() == [
            (1234,),
            (3000,),
        ]
        assert conn.execute("SELECT monthly_amount FROM budgets").fetchone() == (25050,)
    # The backup (and the retired original) keep the untouched dollars.
    with _db(report.backup_dir / path.name) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
        assert conn.execute("SELECT price FROM expenses ORDER BY id").fetchall() == [
            (12.34,),
            (30.0,),
        ]


def test_refused_file_aborts_whole_merge(three_years):
    """A file the cents guard refuses aborts the merge; nothing changes."""
    bad = make_legacy(
        three_years,
        2022,
        migrate=False,
        budgets=[{"category": "Food", "monthly_amount": "abc"}],
    )
    before = {p.name: digest(p) for p in legacy_files(three_years)}
    listing = sorted(p.name for p in three_years.iterdir())
    with pytest.raises(MigrationSafetyError) as excinfo:
        merge_legacy_databases(three_years)
    message = str(excinfo.value)
    assert str(bad) in message
    assert "refusing cents migration" in message
    assert ".merge-work-" not in message
    assert {p.name: digest(p) for p in legacy_files(three_years)} == before
    after = sorted(p.name for p in three_years.iterdir())
    # New files: only the (empty) lock file, plus the empty -wal/-shm a
    # read-only connection can leave (as reads by earlier versions did).
    new = [n for n in after if n not in listing]
    assert all(
        n == "finance.db.merge-lock" or n.endswith(("-wal", "-shm")) for n in new
    ), new
    for name in new:
        if name.endswith("-wal"):
            assert (three_years / name).stat().st_size == 0
    assert not (three_years / "finance.db").exists()


def test_newer_legacy_file_is_refused(tmp_db_dir):
    """A file written by a newer app version is not merged."""
    path = make_legacy(tmp_db_dir, 2025, expenses=[exp("2025-01-01", 1)])
    with _db(path) as conn:
        conn.execute(f"PRAGMA user_version = {HEAD + 1}")
    with pytest.raises(LegacyMergeError, match="newer"):
        merge_legacy_databases(tmp_db_dir)
    assert not (tmp_db_dir / "finance.db").exists()
    assert path.exists()


def test_crash_before_publish_leaves_legacy_usable(three_years, monkeypatch):
    """A crash after the copy but before the rename changes nothing; rerun works."""
    before = {p.name: digest(p) for p in legacy_files(three_years)}

    def boom(_temp):
        raise RuntimeError("simulated crash")

    real_hook = legacy_merge._before_publish
    monkeypatch.setattr(legacy_merge, "_before_publish", boom)
    with pytest.raises(RuntimeError, match="simulated crash"):
        merge_legacy_databases(three_years)
    assert not (three_years / "finance.db").exists()
    assert {p.name: digest(p) for p in legacy_files(three_years)} == before
    assert list(three_years.glob("backup-premerge-*")) == []
    assert list(three_years.glob("finance.db.merging*")) == []

    monkeypatch.setattr(legacy_merge, "_before_publish", real_hook)
    report = merge_legacy_databases(three_years)
    assert report is not None
    with _db(three_years / "finance.db") as conn:
        assert conn.execute("SELECT COUNT(*) FROM expenses").fetchone() == (6,)


def test_hard_crash_leftovers_are_cleaned_up(three_years):
    """Files a killed process left mid-merge are removed by the next merge."""
    (three_years / "finance.db.merging").write_bytes(b"partial garbage")
    (three_years / ".merge-work-20250101-000000").mkdir()
    partial = three_years / "backup-premerge-20250101-000000.partial"
    partial.mkdir()
    (partial / "expenses_2024.db").write_bytes(b"half")
    report = merge_legacy_databases(three_years)
    assert report is not None
    names = sorted(p.name for p in three_years.iterdir())
    assert "finance.db.merging" not in names
    assert ".merge-work-20250101-000000" not in names
    assert partial.name not in names


def test_verification_failure_aborts(three_years, monkeypatch):
    """If the copied rows do not match the source, the merge is abandoned."""
    real_copy = legacy_merge._copy_year

    def lossy_copy(conn, year):
        ranges = real_copy(conn, year)
        conn.execute("UPDATE main.expenses SET price = price + 1")
        return ranges

    monkeypatch.setattr(legacy_merge, "_copy_year", lossy_copy)
    before = {p.name: digest(p) for p in legacy_files(three_years)}
    with pytest.raises(
        LegacyMergeError, match="verification failed for table expenses"
    ):
        merge_legacy_databases(three_years)
    assert not (three_years / "finance.db").exists()
    assert {p.name: digest(p) for p in legacy_files(three_years)} == before
    assert list(three_years.glob("backup-premerge-*")) == []


def test_verification_detects_changed_rows_with_same_sums(three_years, monkeypatch):
    """Row-level comparison catches edits that keep counts and sums."""
    real_copy = legacy_merge._copy_year

    def swapping_copy(conn, year):
        ranges = real_copy(conn, year)
        conn.execute("UPDATE main.expenses SET item = 'tampered'")
        return ranges

    monkeypatch.setattr(legacy_merge, "_copy_year", swapping_copy)
    with pytest.raises(LegacyMergeError, match="row\\(s\\) differ"):
        merge_legacy_databases(three_years)


def test_lock_held_by_another_process_times_out(three_years, monkeypatch):
    """While another merge holds the lock, a second one waits and gives up."""
    monkeypatch.setattr(legacy_merge, "LOCK_TIMEOUT_MS", 200)
    lock = sqlite3.connect(
        str(three_years / "finance.db.merge-lock"), isolation_level=None
    )
    try:
        lock.execute("BEGIN EXCLUSIVE")
        with pytest.raises(LegacyMergeError, match="Timed out"):
            merge_legacy_databases(three_years)
    finally:
        lock.close()
    assert not (three_years / "finance.db").exists()
    assert len(legacy_files(three_years)) == 3


def test_concurrent_merges_run_once(three_years):
    """Two simultaneous starts: one merges, the other finds it done."""
    results = []
    errors = []
    barrier = threading.Barrier(2)

    def run():
        try:
            barrier.wait()
            results.append(merge_legacy_databases(three_years))
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert sum(r is not None for r in results) == 1
    with _db(three_years / "finance.db") as conn:
        assert conn.execute("SELECT COUNT(*) FROM expenses").fetchone() == (6,)
    assert len(list(three_years.glob("backup-premerge-*"))) == 1


def test_retire_failure_still_publishes(three_years, monkeypatch, caplog):
    """If renaming a legacy file fails, finance.db is still used and the stray
    file is reported (never merged again)."""

    def fail(_path):
        raise OSError("locked")

    real_retire = legacy_merge._retire_legacy
    monkeypatch.setattr(legacy_merge, "_retire_legacy", fail)
    report = merge_legacy_databases(three_years)
    assert report is not None
    assert len(legacy_files(three_years)) == 3
    monkeypatch.setattr(legacy_merge, "_retire_legacy", real_retire)
    setup_db.reset_init_cache()
    with caplog.at_level(logging.WARNING, logger="setup.setup_db"):
        setup_db.ensure_database()
    assert "Ignoring 3 legacy per-year DB file(s)" in caplog.text
    assert merge_legacy_databases(three_years) is None


def test_retire_moves_sidecars_and_avoids_clobbering(tmp_db_dir):
    """A -wal sidecar moves with its file; an existing .migrated is kept."""
    path = tmp_db_dir / "expenses_2024.db"
    path.write_bytes(b"db")
    (tmp_db_dir / "expenses_2024.db-wal").write_bytes(b"wal")
    (tmp_db_dir / "expenses_2024.db.migrated").write_bytes(b"older")
    legacy_merge._retire_legacy(path)
    assert not path.exists()
    assert (tmp_db_dir / "expenses_2024.db.migrated").read_bytes() == b"older"
    retired = sorted(p.name for p in tmp_db_dir.glob("expenses_2024.db.migrated-*"))
    assert len(retired) == 2  # the db and its -wal, same timestamp
    assert any(n.endswith("-wal") for n in retired)


def test_stale_finance_wal_is_removed(three_years):
    """A -wal left by a deleted finance.db must not be applied to the new one."""
    (three_years / "finance.db-wal").write_bytes(b"stale")
    merge_legacy_databases(three_years)
    assert (
        not (three_years / "finance.db-wal").exists()
        or (three_years / "finance.db-wal").read_bytes() != b"stale"
    )
    with _db(three_years / "finance.db") as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_unknown_tables_and_columns_are_reported(tmp_db_dir, caplog):
    """Data the app never reads is not merged but is reported (it is backed up)."""
    path = make_legacy(tmp_db_dir, 2025, expenses=[exp("2025-01-01", 5)])
    with _db(path) as conn:
        conn.execute("CREATE TABLE notes (txt TEXT)")
        conn.execute("ALTER TABLE expenses ADD COLUMN memo TEXT")
        conn.commit()
    with caplog.at_level(logging.WARNING, logger="setup.legacy_merge"):
        report = merge_legacy_databases(tmp_db_dir)
    assert report is not None
    assert "notes" in caplog.text
    assert "memo" in caplog.text


def test_non_legacy_names_are_ignored(tmp_db_dir):
    """Only expenses_YYYY.db is merged; other names are left alone."""
    (tmp_db_dir / "expenses_backup.db").write_bytes(b"")
    (tmp_db_dir / "expenses_12345.db").write_bytes(b"")
    assert legacy_files(tmp_db_dir) == []
    assert merge_legacy_databases(tmp_db_dir) is None
    assert not (tmp_db_dir / "finance.db").exists()


def test_get_db_merges_lazily(three_years):
    """The first DB access merges even without the startup hook."""
    setup_db.reset_init_cache()
    with closing(setup_db.get_db()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM expenses").fetchone() == (6,)
    assert legacy_files(three_years) == []


def test_read_path_merges_lazily(three_years):
    """A read before any write also sees the merged data."""
    with setup_db.read_db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM budgets").fetchone() == (3,)


def test_fresh_install_without_legacy_files(tmp_db_dir):
    """No legacy files: reads create nothing; the first write creates finance.db."""
    setup_db.ensure_database()
    with setup_db.read_db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM expenses").fetchone() == (0,)
    assert not (tmp_db_dir / "finance.db").exists()
    assert not setup_db.database_exists()
    setup_db.get_db().close()
    assert (tmp_db_dir / "finance.db").exists()
    with _db(tmp_db_dir / "finance.db") as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == HEAD
        assert conn.execute(
            "SELECT value FROM schema_meta WHERE key = 'money_unit'"
        ).fetchone() == ("cents",)


def test_startup_refusal_fails_loudly(tmp_db_dir, caplog):
    """create_app() raises (and logs CRITICAL) when the merge is refused."""
    from main import create_app

    make_legacy(
        tmp_db_dir,
        2025,
        migrate=False,
        expenses=[exp("2025-01-01", "oops")],
    )
    with (
        caplog.at_level(logging.CRITICAL, logger="main"),
        pytest.raises(MigrationSafetyError),
    ):
        create_app()
    assert "Could not set up the database" in caplog.text
    assert not (tmp_db_dir / "finance.db").exists()


def test_verification_detects_missing_alert_log_rows(three_years, monkeypatch):
    """Alert-log keys missing after the copy abort the merge."""
    real_copy = legacy_merge._copy_year

    def dropping_copy(conn, year):
        ranges = real_copy(conn, year)
        conn.execute("DELETE FROM main.budget_alert_log")
        return ranges

    monkeypatch.setattr(legacy_merge, "_copy_year", dropping_copy)
    with pytest.raises(LegacyMergeError, match="budget_alert_log"):
        merge_legacy_databases(three_years)
    assert not (three_years / "finance.db").exists()


def test_unique_backup_dir_never_reuses_a_name(tmp_path):
    """Two merges in the same second get distinct backup folders."""
    base = tmp_path / "backup-premerge-20250101-000000"
    assert legacy_merge._unique_dir(base) == base
    base.mkdir()
    (tmp_path / "backup-premerge-20250101-000000-2.partial").mkdir()
    assert legacy_merge._unique_dir(base).name == "backup-premerge-20250101-000000-3"


def test_identity_of_missing_file_is_none(tmp_path):
    """A file that does not exist has no identity (and is never cached)."""
    assert setup_db._identity(tmp_path / "nope.db") is None


def test_unreadable_legacy_file_aborts_with_its_name(three_years):
    """A file that is not a database stops the merge and is named in the error."""
    bad = three_years / "expenses_2023.db"
    bad.write_bytes(b"this is not an sqlite database, just some text" * 50)
    with pytest.raises(LegacyMergeError, match="expenses_2023.db: cannot read"):
        merge_legacy_databases(three_years)
    assert not (three_years / "finance.db").exists()
    assert len(legacy_files(three_years)) == 4
    assert list(three_years.glob("backup-premerge-*")) == []


def test_legacy_file_at_previous_head_merges_live(tmp_db_dir, caplog, monkeypatch):
    """A legacy file written before soft delete (v3) merges with live rows.

    _bring_to_head adds deleted_at (v4) to the scratch copy; deleted_at is
    copied like any other column, so every merged row is live (NULL), and the
    new column is not reported as an unknown one.
    """
    with monkeypatch.context() as mp:
        mp.setattr("setup.migrations.MIGRATIONS", MIGRATIONS[:3])
        path = make_legacy(
            tmp_db_dir,
            2025,
            expenses=[exp("2025-01-01", 500)],
            recurring_expenses=[rec("2025-01-01", "", 1000, 1000)],
            budgets=[{"category": "Food", "monthly_amount": 30000}],
        )
    with _db(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
        cols = [r[1] for r in conn.execute("PRAGMA table_info(expenses)")]
        assert "deleted_at" not in cols

    with caplog.at_level(logging.WARNING, logger="setup.legacy_merge"):
        report = merge_legacy_databases(tmp_db_dir)
    assert report is not None
    assert "deleted_at" not in caplog.text
    with _db(tmp_db_dir / "finance.db") as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == HEAD
        for table in ("expenses", "recurring_expenses", "budgets"):
            assert conn.execute(
                f"SELECT COUNT(*), COUNT(deleted_at) FROM {table}"
            ).fetchone() == (1, 0)


def test_merged_category_list_is_the_merged_data_s_categories(three_years):
    """The new file lists the categories the merged rows use, not the defaults."""
    report = merge_legacy_databases(three_years)
    assert report is not None
    with _db(three_years / "finance.db") as conn:
        names = sorted(r[0] for r in conn.execute("SELECT name FROM categories"))
    assert names == ["Bills", "Food", "Fun"]


def test_merge_of_files_without_categories_gets_the_defaults(tmp_db_dir):
    """Legacy files with no categorised rows still leave a usable list."""
    make_legacy(tmp_db_dir, 2025)
    assert merge_legacy_databases(tmp_db_dir) is not None
    with _db(tmp_db_dir / "finance.db") as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM categories")}
    assert names == set(DEFAULT_CATEGORIES)
