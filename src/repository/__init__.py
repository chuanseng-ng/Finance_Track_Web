"""Data-access layer: every SQL statement the routes need lives here.

The repository owns three concerns so routes do not have to:

- **Year routing** — which ``expenses_{year}.db`` file a row lives in (derived
  from its date, or given explicitly), and whether that file exists.
- **Cross-year reads** — rows that span years (recurring expenses, salary,
  custom date ranges) are read through :func:`setup.setup_db.query_multi_year`,
  which ATTACHes the year files read-only in batches below SQLite's limit.
- **Money conversion** — the DB stores integer cents; functions here accept
  dollar amounts on write and return dollars on read
  (:mod:`setup.money`), so routes and templates only ever see dollars.

Modules: :mod:`repository.expenses`, :mod:`repository.recurring`,
:mod:`repository.salary`, :mod:`repository.budgets`, :mod:`repository.system`.
"""

from repository.errors import ConversionFailed, InvalidEdit, RecordNotFound

__all__ = ["ConversionFailed", "InvalidEdit", "RecordNotFound"]
