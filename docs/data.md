# Data & backups

All data lives in one SQLite file, `finance.db`, in `data/` by default
(`/app/data` in Docker). Override the directory with `FINANCE_DB_DIR`.

## Data safety

- **Keep the data directory on a local volume.** The database runs in SQLite WAL
  mode, which relies on shared-memory locking that network file systems (SMB/CIFS,
  NFS) do not implement reliably; a data dir on a network share can corrupt the
  database. On a NAS, point `FINANCE_DB_DIR` (or the Docker `/app/data` volume)
  at a folder on the NAS's own disks, not at a share mounted from another machine.
- **Back up with SQLite's online backup, not a file copy.** While the app is
  running, a plain copy of `finance.db` can miss recent writes still in
  `finance.db-wal` or catch the file mid-write. Use:

  ```sh
  sqlite3 data/finance.db ".backup backups/finance.db"
  ```

  If you have added accounts (**Admin > Accounts**), each person's data is a file of
  its own, and `accounts.db` holds the usernames and hashed passwords. Back them all
  up together:

  ```sh
  (cd data && for f in accounts.db finance.db users/*/finance.db; do
    mkdir -p "../backups/$(dirname "$f")" && sqlite3 "$f" ".backup '../backups/$f'"
  done)
  ```

  A file copy is only safe while the app is stopped (copy the `-wal` and `-shm`
  files too, if present).
- **Restore the whole file, and never hand-edit `user_version`.** The file records
  its schema version in SQLite's `PRAGMA user_version` header, and the app decides
  which migrations to run from it. Restore a backup by replacing the entire
  `finance.db` (with the app stopped, deleting any stale `-wal`/`-shm` next to it) so
  the data and its `user_version` stay consistent; never reset or edit
  `user_version`. Money is stored as integer cents and the file carries a
  `schema_meta` `money_unit = cents` marker; if a migration ever finds data whose unit
  it cannot tell, it refuses to run (requests and `/healthz` fail, and the log names
  the file and table) rather than risk a 100x error. Restore the file from a backup.
- **Deletes are soft for 30 days.** Deleting an expense, recurring expense or budget
  only marks it (`deleted_at`, schema migration v4); it disappears from every total,
  list, export, chart and alert, and can be restored from **Recently deleted**
  (`/deleted`). Rows deleted more than 30 days ago are removed permanently at startup
  and whenever the dashboard or `/deleted` is opened. Re-adding a deleted budget's
  category for the same year revives that budget with the new amount. Re-importing an
  Excel workbook brings deleted rows back as new rows (the import's duplicate check
  only looks at rows that are not deleted).
- **Categories are a fixed list.** The category boxes are drop-downs of the list kept
  under **Admin > Categories**, where an admin adds, renames or removes categories.
  Renaming one renames it on every row that uses it. Renaming it to the name of
  another listed category **merges** the two (after a confirmation): its rows move to
  that category and it leaves the list; if both had a budget for the same year, the
  existing category's budget is kept and the message names the year. One still in use
  (including by rows in Recently deleted) cannot be removed: merge it instead. Upgrading to schema migration v5 fills
  the list with the categories your data already uses (a new database starts with
  Bills, Entertainment, Food, Health, Other, Personal, Shopping and Transport), and
  importing an Excel workbook adds the categories it uses.

## Importing Excel workbooks

**Upload Excel File** (admin only) imports a legacy yearly workbook. Every layout from
2020 on is supported:

| Layout | Expense table | Recurring payments |
|---|---|---|
| 2020-2023 | Below the summary block (header on row 5) | "Recurring Payments" table beside the expense table, one copy per month |
| 2024+ | Below the larger summary block (header on row 9) | `Recurring` sheet (`Price`, or `Price (Month)` from 2026) |

- `Template` and `Summary` sheets are skipped. The daily-total table beside the
  expense table is ignored.
- Prices are in the [home currency](configuration.md#home-currency), with spending entered as negative numbers. A remark such as
  `316.97 RMB` records the original amount and currency.
- A recurring payment repeated month after month (2020-2023), or listed again in the
  next year's workbook, is stored once with its start and end month. When a later
  workbook gives a new price, the old price ends the month before.
- A positive amount among the recurring payments (your salary) is imported as a
  salary period, not as an expense.
- **Missing prices:** if any row has an empty (or non-numeric) Price, nothing is
  imported. The app lists those rows (sheet, Excel row number, date, item) with a
  price box for each. Enter the amounts spent and choose **Import with these
  prices**, or cancel and fix the workbook instead. The upload waits on the server
  for up to an hour.
- Importing the same workbook twice adds nothing. Two identical purchases on the
  same day are both kept.

## Soft delete lifecycle

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Live: add
    Live --> Deleted: Delete (Undo toast)
    Deleted --> Live: Undo / Restore
    Deleted --> [*]: Delete permanently
    Deleted --> [*]: Purged after 30 days
```

Rows deleted more than 30 days ago are purged at startup and whenever the
dashboard or **Recently deleted** (`/deleted`) is opened.

## Upgrading from per-year files

Versions before the single-database change stored one file per year
(`expenses_2024.db`, `expenses_2025.db`, …). On the first start of this version, if
`finance.db` does not exist and such files do, the app merges them into `finance.db`
once, before serving any request:

```mermaid
flowchart TB
    S([First start of this version]) --> Q{"finance.db missing and<br/>expenses_YYYY.db present?"}
    Q -- no --> RUN([Serve requests])
    Q -- yes --> B["1. Back up every year file<br/>data/backup-premerge-TIMESTAMP/"]
    B --> M["2. Migrate each copy to the current schema<br/>and copy its rows into a new file"]
    M --> V{"3. Row counts, money sums<br/>and rows all match?"}
    V -- no --> STOP([Abandon merge, change nothing,<br/>refuse to start])
    V -- yes --> SW["4. Rename to finance.db (atomic);<br/>year files → .db.migrated"]
    SW --> RUN
```

1. Every `expenses_YYYY.db` is copied with SQLite's online backup API into
   `data/backup-premerge-<timestamp>/` (with a `README.txt`). The originals are only
   read during the merge.
2. Each copy is brought to the current schema (including the dollars-to-cents
   migration and its safety checks) and its rows are copied into a new database.
   Row ids are renumbered (they overlapped between files); budgets get an explicit
   `year` column taken from the file they came from.
3. Before switching, the merge checks, per year and table, the row counts, the sum of
   every money column, and the rows themselves. If anything differs, or any file is
   refused (e.g. the cents migration cannot tell its unit), the merge is abandoned,
   nothing is changed, and the app **refuses to start** with the error in the log.
4. The new file is renamed to `finance.db` in one atomic step, and each legacy file
   is renamed to `expenses_YYYY.db.migrated` so it is never merged again.

An expense that an old bug left in the wrong year's file shows up under the year of
its date after the merge (the log counts them). A crash or power cut during the merge
leaves the legacy files untouched and no `finance.db`, so the next start simply
merges again. Stop every running copy of the old version before upgrading.

**Rolling back** to the per-year version: stop the app, delete `data/finance.db` (and
`finance.db-wal` / `finance.db-shm` if present), copy the `expenses_YYYY.db` files from
`data/backup-premerge-<timestamp>/` back into `data/` (or rename the
`expenses_YYYY.db.migrated` files back), then start the previous version. Anything
entered after the merge exists only in `finance.db`, so export it first if you need
it. Starting this version again with the per-year files back in place merges them
again.
