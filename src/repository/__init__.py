"""Data-access layer: every SQL statement the routes need lives here.

All years share one SQLite file, ``finance.db``. The repository owns four
concerns so routes do not have to:

- **Year scoping** — a year is a filter, not a file: an expense belongs to the
  year of its ``date``, a recurring row to its ``start_date``'s, and a budget
  carries an explicit ``year`` column. Years are checked with
  :func:`setup.setup_db.validate_year`.
- **Date ranges** — rows that span years (recurring expenses, salary) are
  matched on their active start/end range; custom date-range reads are plain
  ``BETWEEN`` queries.
- **Soft delete** — every read of a soft-deletable table ANDs in
  :data:`repository.common.LIVE`; only :mod:`repository.trash` sees deleted rows.
- **Money conversion** — the DB stores integer cents; functions here accept
  dollar amounts on write and return dollars on read
  (:mod:`setup.money`), so routes and templates only ever see dollars.

Reads go through :func:`setup.setup_db.read_db` (read-only; never creates the
file), writes through :func:`setup.setup_db.get_db`.

Modules: :mod:`repository.expenses`, :mod:`repository.recurring`,
:mod:`repository.salary`, :mod:`repository.budgets`, :mod:`repository.trash`,
:mod:`repository.system`; shared helpers in :mod:`repository.common`,
exceptions in :mod:`repository.errors`.
"""

from repository.errors import ConversionFailed, InvalidEdit, RecordNotFound

__all__ = ["ConversionFailed", "InvalidEdit", "RecordNotFound"]
