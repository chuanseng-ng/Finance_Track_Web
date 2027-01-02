# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

`AGENTS.md` is the short, tool-neutral summary of these rules for other coding agents;
update it too when a command, rule or convention here changes.

## Overview

A Flask web app for personal finance tracking: daily expenses, monthly recurring
expenses, salary-based remaining spending power, and Plotly expense graphs.
Data is stored in a single SQLite database file, `finance.db`.

## Repository layout

Application source lives under `src/`. Modules import each other as top-level
packages (`from routes...`, `from setup...`, `from db_import...`), so the app
must run with `src/` as the working directory / on `sys.path`. The active
development branch is `main`. `docker/entrypoint.py`
is the container entrypoint (outside `src/`). User-facing documentation lives in
`docs/` (architecture, configuration, deployment, data, development, changelog);
`README.md` is a short overview that links there. The coverage block between the
`<!-- Pytest Coverage Comment:Begin/End -->` markers in `README.md` is rewritten by CI.

## Commands

A root `Makefile` wraps the workflows below (run via Git Bash/WSL on Windows; native
on Linux/CI). `make help` lists targets: `install`, `hooks`, `lint`, `format`,
`typecheck`, `test`, `e2e`, `precommit`, `ci` (all checks), `run`, `docker-build`,
`docker-run`, `translations`, `clean`. `make ci` reproduces the CI `test` job locally. The raw
commands below remain canonical.

Run the app (from `src/`):
- `flask run` — serves the app (Flask app object is `app` in `src/main.py`)
- `python main.py` — runs directly; `FLASK_DEBUG=True` enables debug mode
- `python -m setup.config` — prompts for a password and prints the werkzeug hash for
  `admin_password_hash` / `FINANCE_ADMIN_PASSWORD_HASH`

Tests (from repo root):
- `pytest tests -v --cov` — full suite with coverage
- `pytest tests/routes/test_expense_routes.py::test_add_expense_success` — single test
- `pytest -m e2e tests/e2e` (`make e2e`) — Playwright browser tests (excluded from the
  default run via `addopts = "-m 'not e2e'"`; needs `python -m playwright install chromium`;
  `E2E_CHROMIUM_PATH` / `E2E_CDN_DIR` env vars for offline/sandboxed runs — see `docs/development.md`)

Lint:
- `ruff check` and `ruff format --check` — primary linters used in CI
- `mypy src` — strict type checking (configured in `pyproject.toml`)

Docker:
- `docker build -t finance-track-web .`
- `docker run -p 7070:7070 -e FINANCE_ALLOW_REMOTE=true -e FINANCE_ADMIN_USERNAME=...
  -e 'FINANCE_ADMIN_PASSWORD_HASH=...' -v finance_data:/app/data finance-track-web`
  (without `FINANCE_ALLOW_REMOTE=true` every request through the published port 403s)
- `docker run --rm -it finance-track-web python -m setup.config` — generate a hash

Dependencies: `pyproject.toml` is the single source of truth, pinned by `uv.lock`.
Install all runtime + dev packages with `pip install -e .[dev]` (or `uv sync --extra
dev`). After changing dependencies run `uv lock`: the Docker build uses
`uv export --locked` and fails on a stale lock file.

## Architecture

- **App factory**: `src/main.py:create_app()` builds the Flask app, sets the session
  secret (`FLASK_SECRET_KEY`, else random with a warning), cookie policy (name
  `finance_session`, not Flask's shared default `session`; `HttpOnly`,
  `SameSite=Lax`, `Secure` only when `FINANCE_SECURE_COOKIES` is truthy), a 12h
  `PERMANENT_SESSION_LIFETIME`, and `MAX_CONTENT_LENGTH` = 10 MB (`MAX_UPLOAD_BYTES` in
  `index_routes.py`); registers blueprints, the localhost guard and login gate, and
  calls `setup/config.py:log_startup_warnings()` (logging setup: see **Logging**).
- **Blueprints**: `routes/__init__.py:register_blueprints()` registers the `expense`,
  `recurring`, `salary`, `plot`, `index`, `budget`, `export`, `health`, `vendor`, and
  `trash` ("Recently deleted", `routes/trash_routes.py`) blueprints. The `admin` blueprint (`routes/admin_routes.py`) is registered separately
  under `/admin`, and `auth` (`routes/auth_routes.py`: `/login`, `/logout`) in
  `create_app()`. The `index` blueprint also hosts the `/expenses` list view
  (`GET /expenses`) and the admin-only `/upload_excel`.
- **Plotly.js** (`routes/vendor_routes.py`): `GET /vendor/plotly.min.js` serves the
  bundle shipped inside the installed `plotly` package (works offline, always matches
  the Python figure generator) gzipped when accepted, with an ETag and a 1-year `immutable` cache; the URL
  carries `?v=<plotly version>` and is exposed to every template as `plotly_js_url`.
  All figures render with `include_plotlyjs=False`; chart templates (and the dashboard, always) set `needs_plotly`
  at top level (outside any block) so `base.html` emits the script tag (with `defer`,
  so the ~4.5 MB bundle does not block first paint). The endpoint is login-exempt.
- **Repository layer** (`src/repository/`): the only place SQL is written for
  routes. It owns **year scoping** (a row's year is its date's — `start_date` for
  recurring, an explicit `year` column for budgets; id lookups for edit/delete are
  scoped to the year the client sends, so a wrong year is a 404), and the
  **money boundary** (write functions take dollars and call `to_cents()`; reads return
  dollars). Modules: `expenses` (add/delete, filtered list, categories, `month_summary`,
  category/daily/monthly/range totals, admin date-range read, and the single edit path
  `edit_expense()` + `parse_edit_fields()` with one whitelist, `EDITABLE_COLUMNS`, used by
  both `POST /expense/<id>/edit` and `POST /admin/edit_table`; it re-converts on
  price/currency change; a date edit into another year is a plain UPDATE that keeps
  the id and returns the new `year` with `moved: true`),
  `recurring`, `salary`, `budgets` (incl. the `budget_alert_log` dedupe), `trash`
  (soft-deleted rows: list/restore/purge), `system` (health probe), `categories`
  (the fixed category list: `names()`, `canonical()` — the check every write route
  and `edit_expense()` run, case-insensitive, returning the listed spelling or raising
  `InvalidEdit` — and the admin-only `add`/`rename`/`remove`; see **Categories**), and
  `common.active_rows()` (the one "active in date range" query shared by recurring and
  salary). **Soft delete**: every read of `expenses`, `recurring_expenses` and
  `budgets` must AND in `common.LIVE` (`deleted_at IS NULL`, or use
  `common.live_where(...)`); only `repository.trash` reads deleted rows. Expense list
  reads select `expenses.SELECT_COLUMNS` (never `SELECT *`), so `deleted_at` stays out
  of exports and the admin grid. Errors: `RecordNotFound` / `InvalidEdit` /
  `ConversionFailed` (in `repository/errors.py`), which routes map to 404 / 400 / 502.
  Routes validate input, call currency conversion and the repository, and render.
  Tests that need to fail a DB call patch the repository module's `get_db` / `read_db`
  (e.g. `repository.expenses.read_db`).
- **Data layer**: raw `sqlite3` (no ORM). One database file, `finance.db`, in `data/`
  (overridable via `FINANCE_DB_DIR`). `setup/setup_db.py` has two paths:
  - *Write*: `get_db()` (or the `db_connection()` context manager) creates the file if
    absent, creates the `expenses`, `recurring_expenses`, `salary`, `budgets` (with a
    `year` column, `UNIQUE(year, category)`) and `budget_alert_log` tables plus indexes
    on `expenses(date)`, `recurring_expenses(start_date, end_date)` and
    `salary(start_date)` (money columns are `INTEGER` cents), then calls
    `setup/migrations.py:apply_migrations(conn)` to advance `PRAGMA user_version` to the
    schema head (which writes the `schema_meta` cents marker), and sets
    `PRAGMA journal_mode = WAL`. That setup runs **once per file per process**, cached
    by resolved path + file identity (dev, inode) and re-run if the file disappears or
    comes back at `user_version` 0 (`reset_init_cache()` clears it); every connection
    still gets `PRAGMA busy_timeout = 5000`. `apply_migrations()` reads `user_version`
    first and takes the `BEGIN IMMEDIATE` lock only when a migration is pending.
  - *Read*: `read_db()` (context manager over `open_read_db`) opens the file
    read-only (`mode=ro` URI) and **never creates it**; with no `finance.db` yet reads
    see an empty in-memory DB with the full schema. A file below the schema head is
    migrated once through the write path first. Read-only handlers must use this, not
    `get_db()`. `database_exists()` lets delete/edit paths return "not found" without
    creating the file.
  - *Legacy merge* (`setup/legacy_merge.py`): older versions kept one
    `expenses_{year}.db` per year. `ensure_database()` (called from `create_app()`, and
    lazily by `get_db()`/`read_db()`) merges them once when `finance.db` is missing:
    under a lock (`finance.db.merge-lock`, an SQLite `BEGIN EXCLUSIVE`), each file is
    copied with the backup API into `data/backup-premerge-<ts>/` (built as `.partial`),
    a scratch copy is brought to head with the normal migrations (a
    `MigrationSafetyError` aborts everything), rows are copied into
    `finance.db.merging` with new ids (budgets get `year` from the file name; the alert
    log is de-duplicated), verified per year/table (counts, money SUMs, `EXCEPT` both
    ways, `integrity_check`), then `os.replace`d to `finance.db`; legacy files are
    renamed `*.migrated`. Any failure leaves the legacy files untouched and no
    `finance.db`, and `create_app()` raises (logged CRITICAL). `_before_publish` is the
    test hook for crash simulation.
  - `validate_year(value)` accepts `MIN_YEAR` (2000) through next calendar year and
    raises `ValueError` otherwise; every route that takes a year (query string, JSON
    body, or a date) goes through it. `month_filter(year, month, column)` returns a
    `strftime('%Y-%m', col) = ?` condition plus its bind value.
- **Data safety**: keep the data dir on a **local volume** — WAL mode on SMB/CIFS/NFS
  shares can corrupt the DB. Back up a running instance with
  `sqlite3 data/finance.db ".backup out.db"`, not a file copy (which can miss the
  `-wal` contents or catch a write mid-way). See `docs/data.md` ("Data safety" and "Upgrading
  from per-year files") (the merge, its backup folder, and how to roll back).
- **Money model**: all money is stored as **integer cents** (not floats), so sums are
  exact. `setup/money.py` centralizes conversion: `to_cents()` (Decimal, `ROUND_HALF_UP`)
  on every write bind raises `ValueError` for non-numeric, empty, boolean, non-finite or
  out-of-range input (routes map it to 400), and `to_positive_cents()` also rejects
  amounts ≤ 0; `from_cents()` / `rows_money_to_dollars()` on read. Conversion
  happens at the **repository boundary** (`src/repository/`) — aggregates (summed in
  cents) and list rows are converted back to dollars before reaching routes/templates, so templates and Plotly figures work in dollars and
  need no per-value markup. Money columns are `price`, `price_sgd`, `ori_price`, `amount`,
  `ori_amount`, `monthly_amount` (column names unchanged; `MONEY_COLUMNS` in `money.py`).
  `budget_alert_log.threshold` is a percent, not money, and is excluded. Migration
  `MIGRATIONS[1]` (target_version 2, `setup/migrations.py`) converted legacy `REAL` dollar
  rows ×100. It is guarded: because `user_version` can be reset (restored
  file, external tool) it classifies the money first and skips the ×100 when the
  data is already cents (`schema_meta` `money_unit='cents'` marker, written by
  `MIGRATIONS[2]` / target_version 3, or integer-typed values), and raises
  `MigrationSafetyError` (a `sqlite3.DatabaseError`; rolled back, not cached by
  `get_db()`) when the units contradict. Note `typeof()` is `'real'` for *every*
  number in the legacy per-year files' REAL-declared columns, cents included.
  Migration steps may be SQL strings or callables taking the cursor. The frozen
  per-year `CREATE TABLE` statements live on as `legacy_merge.create_legacy_schema()`
  (used to bring legacy files to head before the merge); `finance.db` has its own
  schema in `setup_db._create_schema()` (money columns `INTEGER`) and shares the same
  migration list and head. Evolve it with new migrations, not by editing those
  statements. `MIGRATIONS[3]` (target_version 4) adds `deleted_at TEXT` to
  `SOFT_DELETE_TABLES` (`expenses`, `recurring_expenses`, `budgets`); it is idempotent
  and skips absent tables. Because the legacy merge brings each per-year file to the
  same head first, `deleted_at` is in `legacy_merge.COPY_COLUMNS` (always NULL in
  legacy data, so merged rows are live). The read path's in-memory fallback runs the
  migrations too, so `deleted_at` filters work before `finance.db` exists.
  `MIGRATIONS[4]` (target_version 5, `seed_categories`) creates `categories`
  (`name TEXT UNIQUE COLLATE NOCASE`) and fills it from the categories rows already
  use (`sync_categories`), or `DEFAULT_CATEGORIES` when there are none. The legacy
  merge does not copy `categories`; `_build()` reseeds it from the merged rows.
- **Categories**: forms offer only the listed categories (`_macros.html`
  `category_select` / `category_field`, fed by the Jinja global `category_names`), and
  the server enforces the list: `POST /add_expense`, `/add_recurring`,
  `/recurring/<id>/edit`, `/budgets` and expense edits (`edit_expense()`, so the admin
  grid too) answer 400 for an unknown category. An expense edit that keeps its
  current (possibly legacy, unlisted) category is allowed; the edit dialogs' JS
  (`selectCategory`) adds such a value as an extra option. Admin > Categories
  (`GET/POST /admin/categories`, `POST /admin/categories/<id>/rename|remove`,
  `templates/admin_categories.html`) manages the list: a rename also rewrites every
  expense, recurring row, budget and alert-log row using it (live and deleted).
  Renaming onto another listed name (case-insensitive) **merges**: rows move to that
  category's spelling and the renamed entry is deleted; `rename()` returns a
  `Renamed` record (`merged`, `rows`, `budgets_dropped`). Where both have a budget
  for a year (`UNIQUE(year, category)`), one is kept (the live one, else the
  target's) and the year is named in the flash; an alert-log month both had keeps
  the target's row. `static/admin_categories.js` confirms a merge before submit. A
  category in use (deleted rows included) cannot be removed; Remove stays clickable
  and its flash says to merge instead. The Excel importer calls
  `sync_categories()` in its transaction, so a workbook's categories join the list.
  Route tests: the seed helpers in `tests/routes/conftest.py` list their category
  first (`ensure_category`); e2e tests add theirs via Admin > Categories
  (`tests/e2e/ui.py:ensure_category`, also called by `add_expense_via_dashboard`).
- **Home currency** (`setup/home_currency.py`): `home_currency()` (Jinja global, read
  once per request) is the currency of every total, budget and chart; never write "SGD"
  in a label or comparison. It is the `schema_meta` key `home_currency`, default SGD. An
  admin sets it (`POST /admin/home_currency`, `system.set_home_currency()`) only while
  no expense, recurring, salary or budget row exists, soft-deleted ones included; after
  that it is locked. Names with `sgd` (`price_sgd`, `to_sgd()`) mean home currency;
  exports and the admin grid show `price_<code>`.
- **Languages** (`setup/i18n.py`, Flask-Babel): every text a person reads is marked in
  English: `_("...")` or `{% trans %}` in templates, `gettext` / `ngettext` in Python
  (`lazy_gettext` for module constants; `str()` it before `jsonify`), and
  `t('... {name}')` (`FTLocale.t`) in `static/*.js`, listed word for word in
  `JS_MESSAGES`. Never build a sentence from pieces or add a plural `s`; use
  placeholders and plural forms. Never call `gettext` inside an f-string
  (Babel cannot see it on Python 3.11). A literal `%` is `%%` inside `_()`. Log messages,
  CLI output and API field names stay English. The language is the menu's choice
  (`ft_lang` cookie), else the browser's, among `LANGUAGES`; text without a
  translation shows in English. `LANGUAGES` is `en` and `zh_Hans`. After changing a
  marked text run `make translations`, fill in the empty `msgstr` in
  `src/translations/*/LC_MESSAGES/messages.po`, and run it again (the `.mo` is
  committed; tests fail on a missing translation or a stale `.mo`).
  Month names come from `month_year()` / `month_name()` / `month_abbr()` /
  `day_month()`, never `strftime("%B")` (the Excel importer's English months excepted).
  An app built in a test without `create_app()` needs `init_i18n(app)`.
  `tests/setup/test_i18n.py` renders every page with a catalog that marks each text
  and fails on any that skipped it; add new pages to its list.
- **Currency conversion**: `setup/setup_stg.py:cfg_setup()` loads
  `cfg/user_config.yaml`. `to_sgd(cost, currency)` is the single conversion path for
  every write route: with no API URL (no key and `error_bypass` true) the amount passes
  through as home currency; otherwise `convert_to_sgd()` calls exchangerate-api.com with a
  `(3, 7)` connect/read timeout and caches each currency's rate for 6h
  (`RATE_CACHE_TTL_SECONDS`; `clear_rate_cache()` empties it). A failed conversion
  returns `None`, which routes map to 502. YAML config is read through
  `setup/config.py:load_yaml_config(path)`, which re-parses only when the file's
  (mtime, size) changes (`clear_config_cache()` for tests), so edits apply without a
  restart. `setup_stg.get_api_url()` is memoized on the same key; `reload=True` forces
  a re-read.
- **Legacy import**: `db_import/db_import.py` reads the legacy workbooks in two steps:
  `parse_workbook()` turns every sheet into records without touching the DB, then
  `update_database_from_excel(source, price_overrides=None)` writes them in one
  transaction. Month sheets open with a summary block; the expense table's header is
  the first row below the first blank column-B cell, and columns are located by the
  **first** occurrence of each name (the header row also holds a daily-total `Date`
  column and, in 2020-2023 workbooks, a "Recurring Payments" side table, read by
  position). `Template`/`Summary` sheets are skipped. Side-table rows merge into one
  recurring row per run of months; `Recurring` sheets (2024+) take `Price` or
  `Price (Month)` and month names such as `Sept`. A **positive** recurring price is
  income and becomes a `salary` period (a new salary closes the previous one, as in
  the app). Recurring rows store monthly amounts (`price_sgd` in the home currency, `ori_price` in
  the original currency), like rows added in the app. A remark such as `316.97 RMB` sets the
  original amount and currency (`RMB`->`CNY`, `NTD`->`TWD`). Dedupe looks at
  **live** rows only (a soft-deleted row does not block its re-import): expenses as a
  multiset on date/category/item/location/SGD price (identical same-day purchases are
  all kept; re-import adds none); recurring rows are skipped when an existing row
  covers their months, extended when contiguous, and a later workbook's new price
  ends the old open-ended row. A blank or non-numeric Price raises `BlankPriceError`
  (nothing imported). `/upload_excel` is for the admin and accounts (`auth.manages_data()`)
  and takes a multipart `.xlsx` upload (≤ 10 MB; larger gets a friendly 413 page),
  parsed from memory. When prices are missing it renders `upload_fix.html` with a
  price box per row and holds the upload in `data/pending_uploads/<token>.xlsx`
  (token in the session, discarded after an hour, on cancel or on import);
  `POST /upload_excel/fix` re-reads the held file and imports it with the typed
  prices (stored as spending), `POST /upload_excel/cancel` drops it. It asks for no
  year (rows carry their own dates); a legacy `year` form field is accepted and
  ignored.
- **Admin panel**: session-based auth (`session["admin_logged_in"]`).
  `admin_routes.get_admin_credentials()` returns `(username, password_hash)` from env
  vars or `cfg/user_config.yaml` (see **Configuration**), cached on the file's
  `(mtime_ns, size)` plus the admin env vars, so edits apply without a restart.
  `edit_table` reads via `repository.expenses.expenses_between()` (read-only) and
  applies edits through `repository.expenses.edit_expense()` — the same whitelist and
  validation as the expense list; the grid posts one JSON `{id, fields}` edit per row.
  `/admin/categories` manages the category list (see **Categories**).
  `/admin/dashboard` shows `repository.system.stats()` (live row counts, first/last
  expense date, deleted rows, categories, database file and size incl. `-wal`) and the
  last Excel import, which `update_database_from_excel()` stamps in `schema_meta`
  (`last_import`, UTC, via `system.record_import()` inside its transaction), plus a
  backup hint.
- **Accounts** (`repository/accounts.py`, `data/accounts.db`): people the admin adds under
  `/admin/accounts` (`admin_routes.accounts`, `reset_account_password`,
  `set_account_active`). `/login` tries the configured logins, then
  `accounts.verify()`, which puts `account_id` and `account_version` in the session.
  `setup_db.db_path()` then returns `users/<id>/finance.db`; the configured logins, and
  code outside a request, get the root `finance.db`. `require_login` ends the session
  when the account is off or its `version` moved (password change, reset, on/off) and
  sets `g.account`. Accounts never get `admin_logged_in`. Anything cached per person must
  be keyed on the account (`forms.js` uses `data-ft-account`), and budget-alert
  emails go to the account's own address (`schema_meta` `alert_email`, resolved in
  `setup_stg.get_smtp_config()`), never to `alert_email_to`. Accounts have
  `/account/settings` and `/account/password`. Routes that manage a person's own data
  (categories, home currency, Excel import) check `auth.manages_data()` (an account, or
  the admin for the shared data); everything else under `/admin` checks
  `admin_logged_in`. Tests: `tests/routes/test_accounts.py`.
  **Starting the app by hand** (`import main`) opens the real `data/` folder: set
  `FINANCE_DB_DIR` to a temporary folder first.
- **Error pages** (`routes/errors.py`): `register_error_pages()` answers every HTTP
  error with `error.html`, or JSON for the pages' own fetch calls (`auth.wants_json()`:
  a JSON body or an `X-CSRFToken` header). A page view that fails returns
  `error_page(500)`, never JSON. `require_login` gives fetch calls a 401 with
  `SESSION_ENDED`. Form errors go in the form: `FTForms.showFormError(form, message)`.
- **Logging**: modules use `logging.getLogger(__name__)`; nothing configures logging at
  import time. `main.configure_logging()` (called by `create_app()`) runs
  `basicConfig(level=WARNING)` (a no-op if handlers exist) and sets the app's own
  packages (`main`, `setup`, `routes`, `repository`, `db_import`) to INFO. Route error
  handlers use `logger.exception()` and catch specific exceptions, not `Exception`.
- **Time zone** (`setup/clock.py`): every "what is today / this month / this year"
  goes through `clock.now()` / `clock.today()` (naive, in the user's zone), never
  `datetime.now()` / `date.today()`, because the server clock is often UTC. Zone
  order: `FINANCE_TIMEZONE` / `timezone` (YAML) > the browser's zone in the `ft_tz`
  cookie (set by the inline head script in `base.html`, which reloads a GET once if
  the page was drawn in another zone) > `DEFAULT_TIMEZONE` (`Asia/Singapore`).
  `clock.timezone_info()` (Jinja global) feeds that script and the admin dashboard.
  `tzdata` is a runtime dependency (Alpine/Windows have no zone files). Tests: the
  autouse `system_clock` fixture (`tests/conftest.py`) makes `clock.now()` the
  machine's local time to match tests' `date.today()`; override the fixture and
  patch `clock._utc_now` to test real zones.
- **Templates**: Jinja2 templates in `src/templates/`, Bootstrap 5 + custom design
  system. All pages extend `templates/base.html`, which holds the shared `<head>`
  (Bootstrap CDN, `static/css/app.css`, plotly.js when `needs_plotly`),
  navbar and script includes; child templates override the `title`, `head_extra`,
  `content`, and `scripts` blocks. The navbar is one fixed set for logged-in users
  (`nav_item` macro in `base.html`, active state from `request.endpoint`): Dashboard,
  Expenses, Recurring, Income, Budgets, a **Reports** menu (`#nav-reports`: month and
  year charts, spending by category, custom date range), a **More** menu (`#nav-more`:
  Recently deleted, Admin), Logout and the dark-mode toggle. Pages do not add
  their own nav links.
  **Dashboard** (`GET /`, `?month=YYYY-MM`; a bad, pre-2000 or future month flashes and
  redirects to `/`): month arrows (`#ft-month-prev` / `#ft-month-next`, none past this
  month), spending and balance, the category donut, budget bars, the last
  `RECENT_COUNT` (8) expenses of that month with a "View all" link to `/expenses`, and
  one Add an Expense form (`#add-expense`; a floating `#ft-fab` button scrolls to it on
  phones). Budget-alert emails are sent only when viewing this month. Adding a
  recurring expense is on `/recurring` (a `<details id="add-recurring">` form, open when
  there are none); `/plot_custom_expenditure` with no dates shows its date form.
  `templates/_macros.html` provides the shared `field` and `quick_add_card` form macros
  (`{% from "_macros.html" import field, quick_add_card %}`), plus the category
  drop-down macros `category_select` / `category_field`, `currency_select` /
  `currency_field` (`setup_stg.currency_choices()`, home currency first; Jinja global),
  `money_field` (decimal keypad), `budget_figures` (`SGD 155.57 of 150.00 (103.7%)`:
  the real percentage; only the bar width is capped) and `flash_messages`. `base.html`
  shows flashed notices at the top of every page unless the page sets `own_flashes`
  and calls `flash_messages()` next to its form. Item/location text is any characters
  up to `repository.common.MAX_TEXT_LENGTH` (100; `check_text_length()`, Jinja global
  `max_text_length`); an expense edit checks it only when the value changes. Toasts:
  `FTUndo.showToast` / `FTUndo.showError` (`undo.js`); no `alert()`. Static assets live
  in `src/static/` (served at `/static`).
- **App icon** (`src/static/icons/`): `icon.svg` is the master (a budget ring on the
  slate tile, emerald accent); `icon-32.png`, `apple-touch-icon.png` (180),
  `icon-192.png` and `icon-512.png` are exported from it. `base.html` links the SVG
  and 32px favicons, the touch icon and `static/site.webmanifest` (installed-app
  name and icons), and uses the SVG as the navbar mark (`.brand-icon`); `README.md`
  shows it too. Change the SVG, then re-export the PNGs at the same sizes
  (`tests/routes/test_app_icon.py` checks the manifest sizes).
- **Design system** (`src/static/css/app.css`): a "statement" theme layered on
  Bootstrap. It defines `--ft-*` design tokens (color, shadow, radii) per theme, keyed
  on `data-bs-theme` (light/dark), then re-points Bootstrap's own `--bs-*` variables
  (e.g. `--bs-primary`, `--bs-success`, `--bs-body-bg`, fonts) at those tokens so
  existing utility classes inherit the brand with no markup churn. Palette: cool paper
  background, ink text, one deep petrol accent (`#0b5d73` light / `#6cc4d1` dark),
  `--ft-positive` / `--ft-danger` for money left / overspent; one typeface, Hanken
  Grotesk, with tabular figures everywhere. Panels (`.card`) are flat with a hairline
  border (no shadow, no hover lift); list tables sit in a panel
  (`.table-responsive:has(> .ft-table)`); row icon buttons are quiet until hovered;
  labels are sentence case (no all-caps). The dashboard opens with `.ft-statement`: the
  month's spending as the one large, light figure (`.ft-lead .metric-value`), and
  "Left from salary" with a salary-used bar (`.ft-meter`, fed by `monthly_income`).
  Money on screen goes through the Jinja filter `money` (`setup/money.py:format_money`,
  `4,626.20`); values JS or forms read back (`data-*`, input values) stay plain
  `"%.2f"`. `short_date` (`setup/clock.py`) shows `31 Dec` in month-scoped lists. The
  dark-mode toggle is an icon button (`.ft-theme-toggle`, moon/sun SVGs shown by CSS;
  `theme.js` sets `aria-pressed`). Chart colours: `charts._CATEGORY_COLOURS` is a
  colour-blind-checked 10-colour palette; `figure_html(fig, modebar=False)` hides
  Plotly's toolbar (the dashboard donut); `theme.js` also sets the chart font and the
  donut's slice-gap colour per theme.
  Add classes/tokens here: inline `style=` attributes are blocked by the CSP
  (`style-src-attr 'none'`). Every data table carries `.ft-table` and marks its cells
  with the shared helpers: `cell-nowrap` (dates, codes), `cell-num` (money/ids:
  right-aligned, tabular, one line; its `<th>` gets `text-end`), `cell-actions`
  (buttons side by side, right-aligned), `cell-wide` (free text that should take
  the wrap) and `cell-sub` (a muted second line, e.g. the original-currency amount).
  `.ft-list` (the expense list) turns each row into a two-line grid below 768px;
  row buttons use the `edit_icon_button` / `delete_icon_button` macros (`.ft-icon-btn`).

## Configuration

`src/cfg/user_config.yaml` holds the exchange-rate API key, admin credentials and SMTP
password — treat it as sensitive. It is gitignored and excluded from Docker builds by
`.dockerignore`. `user_config_copy.yaml` is the template. Keys: `api_key`,
`error_bypass`, `admin_username`, `admin_password_hash` (werkzeug hash from
`python -m setup.config`; quote it in YAML), `admin_password` (deprecated plaintext
fallback), `app_username` / `app_password_hash` (optional everyday user for `/login`;
hash only), `allow_remote` (bool, default `false`), `trusted_proxies` (int 0-5, default
`0`), `budget_alert_threshold` (percent,
default `90`), and the optional email-alert keys `smtp_host`, `smtp_port`, `smtp_user`,
`smtp_password`, `smtp_from`, `alert_email_to` (email is disabled unless both
`smtp_host` and `alert_email_to` are set), and `timezone` (IANA name; see
**Time zone**).

The committed `.claude/settings.json` denies Claude Code's `Read`/`Edit` tools on
`user_config.yaml`, so credentials stay out of agent sessions. This is a tool-level
guard, not a sandbox: do not work around it with shell commands (`cat`, `grep`, ...).
Use `user_config_copy.yaml` for the key layout; ask the user if a real value matters.
Personal overrides belong in the untracked `.claude/settings.local.json`.

**Environment variables** (`src/setup/config.py`; env wins over the YAML):
- `FINANCE_ALLOW_REMOTE` (`true`/`false`) → `allow_remote`
- `FINANCE_TRUSTED_PROXIES` (`0`-`5`) → `trusted_proxies`. When > 0, `create_app()`
  wraps the app in werkzeug `ProxyFix(x_for=n, x_proto=n)` so `request.remote_addr`
  (localhost guard, login rate limit) is the real client behind a reverse proxy;
  when 0, a request carrying `X-Forwarded-For` logs a one-time warning
  (`config.warn_untrusted_forwarded_for`). Only safe if the app's port is reachable
  solely through the proxy. Guide: `docs/remote-access.md`.
- `FINANCE_ADMIN_USERNAME` → `admin_username`
- `FINANCE_ADMIN_PASSWORD_HASH` → `admin_password_hash` (preferred);
  `FINANCE_ADMIN_PASSWORD` → `admin_password` (plaintext, deprecated)
- `FINANCE_APP_USERNAME` / `FINANCE_APP_PASSWORD_HASH` → `app_username` /
  `app_password_hash` (`config.resolve_app_credentials`; a half-set pair or a malformed
  hash is logged and ignored)
- `FINANCE_TIMEZONE` → `timezone` (IANA name; see **Time zone** under Architecture)
- `FINANCE_DB_DIR` — DB directory (default `data/`; `/app/data` in Docker)
- `FLASK_SECRET_KEY` — stable session/CSRF key
- `FINANCE_SECURE_COOKIES` — set the session cookie `Secure` flag (use behind HTTPS)
- `PUID` / `PGID` — Docker only: uid:gid the app runs as (default `100:101`)

`resolve_admin_credentials()` applies the precedence (env over YAML; within a source a
hash over plaintext). A plaintext password is hashed once per config change with a
deprecation warning; a malformed hash is logged and disables login. At startup
`log_startup_warnings()` warns when admin credentials are unset or when `allow_remote`
is false and `/.dockerenv` exists, and `check_data_dir_writable()` logs an error naming
the data dir and the process uid/gid if it cannot be written.

**Security layers:**
- The app accepts localhost requests only by default (`allow_remote: false`). Set
  `FINANCE_ALLOW_REMOTE=true` (or `allow_remote: true`) to allow LAN/network access.
  **Docker gotcha:** under the `false` default the `setup/auth.py` localhost guard 403s
  any source IP that isn't `127.0.0.1`/`::1`. A published port (`-p 7070:7070`)
  delivers host traffic from the Docker bridge gateway (`172.17.0.x`), so every route —
  including `/healthz` and `/login` — 403s from the host while the container still
  reports *healthy* (its `HEALTHCHECK` probes from inside). Fix: run with
  `-e FINANCE_ALLOW_REMOTE=true`. The 403 has a plain-text body
  (`config.FORBIDDEN_BODY`) naming that setting, each rejected IP is logged once, and
  startup warns when the app looks containerised with `allow_remote` false.
- All routes except `_EXEMPT_ENDPOINTS` in `setup/auth.py` (`/login`, `/admin/login`,
  `/healthz`, `static`, `/vendor/plotly.min.js`) require an authenticated session
  (`session["logged_in"]`). The login gate at `/login` accepts the admin credentials
  and, when configured, the separate everyday app user (`app_username` /
  `app_password_hash`, read by `admin_routes.get_app_credentials()`;
  `auth.verify_credentials` checks both in constant time). The app user never gets
  `session["admin_logged_in"]`: `/admin/login` checks the admin credentials alone, so
  the everyday password cannot reach raw table edits, Excel import or purge. Logging
  in via `/admin/login` also sets `logged_in` (no double login required).
  Admin-only pages redirect through `admin_routes.admin_login_redirect()`, which adds
  `?next=<page>` (POST-only import steps pass the upload page); `/admin/login`
  carries it in a hidden field and returns there after login (`safe_next_url`,
  same-origin only; otherwise the admin dashboard). A GET of `/admin/login` by an
  admin goes straight on.
- CSRF protection is provided by `flask-wtf` (`CSRFProtect`). HTML forms include
  a hidden `csrf_token` field; JSON `fetch` calls send `X-CSRFToken` via the
  `<meta name="csrf-token">` tag in the page head. A rejected token is answered by
  `auth_routes.csrf_error` (400): `csrf_error.html` for forms, JSON
  `{"success": false, "error": ...}` for `fetch` calls; when `SESSION_COOKIE_SECURE` is
  on but the request is plain http, the message names `FINANCE_SECURE_COOKIES`.
- A stable `FLASK_SECRET_KEY` env var is recommended in networked deployments;
  the `os.urandom` fallback invalidates sessions and CSRF tokens on restart.

**Login and transport hardening:**
- `setup/login_security.py:safe_next_url()` only accepts same-origin path redirects
  (one leading `/`, no scheme/netloc, no `//` or `/\`, no control characters); anything
  else falls back to `/` (open-redirect guard).
- `LoginRateLimiter`: in-memory per-IP sliding window shared by `/login` and
  `/admin/login` (kept in `app.extensions`, so per-process and fresh per `create_app()`).
  `record_failure()` logs a `Failed login from <ip> ...` warning for every failure
  (the remote-access guide uses it to check the real client IP behind a proxy).
  5 failures within 300s → 429 until the window passes; a success clears only
  that IP's failures for the same username.
- `setup/auth.py:verify_credentials()` always evaluates both the username check
  (`usernames_match`, constant-time `hmac.compare_digest`) and `check_password_hash`.
- A successful login calls `session.clear()` (no session fixation) and makes the session
  permanent (12h lifetime).
- Budget-alert email (`setup/notify.py`) uses `SMTP_SSL` on port 465; any other port
  requires STARTTLS with a verified certificate (`StartTLSUnavailableError` otherwise,
  never plaintext).
- `/export` neutralizes spreadsheet formulas: string cells starting with `=`, `+`, `-`,
  `@`, tab or CR get a leading `'` (`export_routes.neutralize_formula`).

**Content-Security-Policy (strict `script-src` and `style-src`):**
- `setup/security_headers.py` sets (via `setdefault`, so a route's own CSP wins)
  `frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none';
  script-src 'self' 'nonce-<n>' <SCRIPT_CDN_ORIGINS>; script-src-attr 'none';
  style-src 'self' 'nonce-<n>' <STYLE_CDN_ORIGINS>; style-src-attr 'none'`.
  `csp_nonce()` makes one `secrets.token_urlsafe(16)` per request (on `flask.g`) and is
  a Jinja global; `build_csp(nonce)` builds the header. `SCRIPT_CDN_ORIGINS` is exactly
  `cdn.jsdelivr.net` (Bootstrap), `code.jquery.com`, `cdn.datatables.net` (admin grid);
  plotly.js is same-origin (`/vendor/plotly.min.js`). No `'unsafe-inline'`, no
  `'unsafe-eval'` (plotly.js draws scatter/pie charts without eval — verified by e2e).
  `STYLE_CDN_ORIGINS` is `cdn.jsdelivr.net`, `cdn.datatables.net`.
- **Adding styles**: classes in `static/css/app.css`, never `style=` attributes or
  un-nonced `<style>` (both blocked). A value known only at render time goes in a
  `data-*` attribute and is applied by the page's static JS through the CSSOM
  (`el.style.width = ...`, which CSP does not govern): budget progress bars use
  `data-pct` (`dashboard.js`), chart divs `data-ft-width`/`data-ft-height`
  (`plots.js`). plotly.js would create two `<style>` elements; `base.html`
  pre-creates them (`plotly.js-style-global`, and plotly's MapLibre CSS id) with the
  nonce so plotly fills them via `insertRule`. `test_plotly_style_elements_are_precreated`
  checks those ids against the installed plotly.js.
- **Adding scripts**: page logic goes in `src/static/<page>.js` loaded with
  `<script src>`; bind events with `addEventListener` + `id`/`data-*` attributes
  (delegation for repeated rows, e.g. `data-ft-edit`, `data-ft-delete`). Never add
  `on*=` attributes or `javascript:` URLs (blocked by `script-src-attr 'none'`). A
  script that must be inline gets `nonce="{{ csp_nonce() }}"` (only the theme bootstrap
  in `base.html` does). Server data for JS goes in `data-*` attributes or a
  `<script type="application/json">` block (not executed; CSP does not apply).
- **Spending charts**: `charts.spending_bars(rows)` (zero-based bars, accent colour) with
  `charts.spending_summary(rows)` as caption and `chart_table(label, rows)`
  (`_macros.html`) below it. Pass every day or month, spent or not; give other figures
  an `alt=` in `figure_html()`.
- **Visitor formats** (`static/locale.js`): the server writes ISO dates and `1,234.56`;
  the script rewrites them for `navigator.language`. Dates go through the `date_text()`
  macro; numbers are picked up in `.cell-num`, `.metric-value` and `[data-ft-num]` (only
  on text the app wrote, never user text). `FTLocale.apply(node)` after swapping markup.
- **Font and theme**: Hanken Grotesk is served from `static/fonts` (`@font-face` in
  `app.css`; no Google Fonts request). The theme follows `prefers-color-scheme` until the
  toggle stores a choice. Form-field borders use `--ft-border-input` (3:1 contrast).
- **Page structure**: one `<h1>` per page (looks come from `.h2`/`.h3` classes), content in
  `<main id="main" tabindex="-1">` (skip-link target), a label or `aria-label` per field;
  `tests/routes/test_accessibility.py` checks every page.
- **Plotly**: never `fig.to_html()` (inline `Plotly.newPlot`). Use
  `setup/charts.py:figure_html(fig)`: a `<div data-ft-plot>` plus the figure as a
  `<script type="application/json">` block (`<`, `>`, `&` JSON-escaped);
  `static/plots.js` (loaded by `base.html` when the template sets `needs_plotly`, before
  `theme.js`) calls `Plotly.newPlot`. plotly.js, `plots.js` and `theme.js` are all
  `defer`, so they run in that order after parsing; page scripts in the `scripts`
  block run earlier (not deferred) and must not use `Plotly`.
- Page scripts: `dashboard.js` (Add an Expense with toasts; after an add it re-fetches
  the page and swaps every `[data-ft-live]` block by id (`#ft-dashboard-live`,
  `#ft-recent-live`), then calls `FTPlots.render` / `FTTheme.restylePlots`; the `#ft-fab`
  button; budget notification), `forms.js` (every page: `data-ft-remember-currency` /
  `data-ft-remember-category` selects remember the last choice in `localStorage`, and the
  item name suggests its last category),
  `budgets.js`, `expenses_list.js` / `recurring_list.js` (edit modals; `recurring_list.js`
  also submits the Add Recurring form; on `/expenses` a
  tap on a `tr.ft-row-clickable` opens Edit and the filter drop-downs submit on change), `edit_table.js`
  (admin DataTables grid), `localtime.js` (`/deleted` timestamps), `plots.js`,
  `theme.js`, `undo.js`.
- Tests: `tests/setup/test_security_headers.py` (nonce per request and matching the
  page, no unsafe sources, no inline handlers / un-nonced scripts on any page). The e2e
  `page` fixture (`tests/e2e/conftest.py:watch_csp`) fails a test on any console message
  mentioning "Content Security Policy" (plus a `securitypolicyviolation` listener);
  `tests/e2e/test_csp.py` walks every page in light and dark mode.

**Core routes:**
- `GET /expenses` — filterable, paginated expense list (`year`, `month`, `category`, `q`).
- `POST /expense/<id>/edit` — inline edit with column whitelist (`EDITABLE_COLUMNS` in
  `repository/expenses.py`); JSON body carries `year`. Changing `price` or `currency` re-runs
  `to_sgd()` and updates `price`, `currency`, `price_sgd` together; changing the date
  into another year keeps the row (same `id`), and the response returns the new `year`
  with `moved: true`.
- `POST /expense/<id>/delete` — soft-delete a single expense row (see **Undo for deletes**).
- `GET /budgets` — the year's per-category monthly budgets (`?year=`, with year arrows)
  with each one's spend and progress bar for a month (this month for the current year,
  December for a past year, January for next year; `repository.budgets.progress()`, shared
  with the dashboard). A row's Edit button swaps the amount for an input (`budgets.js`);
  `POST /budgets` upserts by category. `budgets.carry_over(year)` copies last
  year's budgets into the current year once (on `GET /` and `GET /budgets`), only while
  that year has none; the `schema_meta` key `budgets_carried_<year>` stops a repeat; `POST /budgets/<id>/delete` soft-deletes (see **Undo for deletes**).
- `GET /plot_category_breakdown` — Plotly donut of spending by category; also embedded on the dashboard.
- `GET /export` — CSV or XLSX download of the filtered expense table (`format=csv|xlsx`).

**Data and correctness:**
- **Multi-year reads**: dashboard recurring/salary lookups and the custom-range plot
  query the single `finance.db` by date range. The custom-range plot has no span cap (it validates only
  `start <= end`); `range_daily_totals()` is one indexed `GROUP BY date` query.
- **Migration runner**: `setup/migrations.py:apply_migrations(conn)` is called inside
  `get_db()` after table creation. It advances `PRAGMA user_version` forward-only using
  `BEGIN IMMEDIATE`. Schema changes append `(target_version, sql)` tuples to
  `MIGRATIONS`; the last entry's version is the schema head.
- **`/healthz`**: `src/routes/health_routes.py` — probes `finance.db` (creating it, or
  running a pending legacy merge, if needed) and returns
  `{"status":"ok"}` / 200 or `{"status":"error"}` / 503 (logging the cause). Exempted from
  the login gate via `_EXEMPT_ENDPOINTS` in `setup/auth.py`. The Dockerfile adds a
  matching `HEALTHCHECK`.
- **Hot-reloadable config**: `setup_stg.get_api_url(reload=True)` re-reads
  `user_config.yaml` without a process restart; `admin_routes.get_admin_credentials()`
  re-resolves whenever the file's mtime/size or the admin env vars change. Tests should
  patch these accessors, not module-level constants.

**Engineering:**
- **Dependency manifests**: `pyproject.toml` is the sole source of truth (pinned by
  `uv.lock`). Install with
  `pip install -e .[dev]` or `uv sync --extra dev`.
- **Strict mypy**: `[tool.mypy] strict = true` against `src/`. Public function
  signatures are annotated; third-party stubs (`types-PyYAML`, `types-requests`,
  `pandas-stubs`, `openpyxl-stubs`) live in `[dev]`. `plotly.*` and `flask_wtf.*`
  are exempted via `ignore_missing_imports`.
- **Pre-commit hooks**: `.pre-commit-config.yaml` runs `ruff` (with `--fix`),
  `ruff-format`, and basic hygiene checks (trailing whitespace, EOF newline,
  YAML/TOML validity, large-file guard). Install locally with `pre-commit install`;
  CI also runs `pre-commit run --all-files`.
- **Integration tests**: route tests use real SQLite in `tmp_path` instead of
  mocking `get_db`. Seed helpers live in `tests/routes/conftest.py`
  (`seed_expense`, `seed_budget`, `seed_recurring`, `seed_salary`). Currency
  conversion is patched out via the `no_currency_conversion` autouse fixture
  so routes skip the live HTTP call.

**Features:**
- **Multi-currency display**: under the spending total the dashboard lists
  "Everyday expenses" and "Recurring (this month)" separately, each with its
  foreign-currency amounts (`spending_breakdown`; home-currency amounts get no
  line of their own; hidden when it would only repeat the total). Recurring
  amounts are per month (`recurring.month_totals(year, month)`), and budgets
  (dashboard, `/budgets`, alerts) and the year chart count them too; the daily and
  custom-range charts are everyday expenses only, and say so. The
  expense list's `Amount` cell is the home-currency amount, with `<price> <currency>` above
  it only for other currencies. Both category donuts (dashboard and
  `/plot_category_breakdown`) come from `setup/charts.py:category_pie()`:
  everyday slices plus hatched `"<category> (recurring)"` slices in the
  category's colour, no legend (`PIE_LAYOUT`) and a `PIE_CAPTION` note;
  everyday slices' hover lists their foreign-currency amounts. No two
  neighbouring slices (a ring: last touches first) share a colour:
  `_slice_order()` moves a recurring slice away from its own everyday slice,
  `category_colours(daily, recurring)` (also used by the dashboard's category
  totals) keeps the usual palette order and only steps to the next colour
  when a neighbouring slice already has it,
  and an unavoidable own-category neighbour gets a lighter tint.
- **Salary schema**: `salary` has `ori_amount` and `currency` columns
  (added via `MIGRATIONS[0]`, target_version 1, in `src/setup/migrations.py`).
  Legacy rows have `NULL` for both and are treated as SGD-only.
  `POST /add_salary` writes all three values, plus the optional `employer`
  (`MIGRATIONS[5]`, target_version 6, adds `salary.employer TEXT`; legacy rows are
  NULL, shown as blank; it is in `legacy_merge.COPY_COLUMNS`).
- **Income page** (`GET /income`, `salary_routes.income`, `templates/income.html`,
  `static/income.js`; linked from the dashboard): the current salary, the
  Add a Salary form and every salary newest first
  (`repository.salary.list_salaries()`, `is_current` = active today).
  `POST /salary/<id>/edit` changes amount, currency and employer only (re-converting to
  the home currency); dates are fixed because each salary ends the day before the next starts.
  `salary.add_salary()` keeps that chain for a backdated start too (`end_before_next()`,
  shared with the Excel importer; a second salary on the same start date is a 400).
  `POST /salary/<id>/delete` is permanent (no Undo): the salary that ended the day before
  takes over the deleted one's end date.
  `salary.active_total()` prorates: each salary counts for the share of the month's days
  it is in force, so a mid-month raise blends the two.
- **Recurring expense management** (`src/routes/recurring_routes.py`): `GET /recurring`
  renders an "Active Recurring Expenses" panel (`templates/recurring_list.html`) listing
  rows across all years. Rows that ended before today (`end_date < today`;
  open-ended rows always show) are hidden, with a count and a `?show=all` link
  (`recurring.list_recurring(not_ended_on=...)`, `count_ended()`).
  `POST /recurring/<id>/edit` and `POST /recurring/<id>/delete`
  take `year` in the JSON body (the start date's year, as the list shows it). `start_date`
  is immutable; all other fields are editable. A recurring row stores
  two **per-month** amounts, whether or not it has an end date: `ori_price` (as entered)
  and `price_sgd` (converted). Until v7 a fixed-term row's `ori_price` was the total over
  its months; `MIGRATIONS[6]` (target_version 7) divided those once, guarded by the
  `schema_meta` `recurring_ori_price_unit` marker. A cleared end_date is stored as `''` (not `NULL`) so the dashboard filter
  (`end_date = '' OR end_date >= ?`) keeps counting it.
- **Budget alerts** (`src/routes/index_routes.py`, `src/setup/notify.py`): on dashboard
  load (`GET /`), each category whose month-to-date spend reaches
  `budget_alert_threshold`% of its budget (uncapped `raw_pct`, default 90%, read via
  `setup_stg.get_budget_alert_threshold()`) is collected into `budget_alerts`. The
  dashboard renders a dismissible `alert-danger` banner plus a `<script
  type="application/json" id="budget-alerts-data">` bridge that drives a Web
  Notification (guarded by `sessionStorage` so it fires once per browser session; the
  banner is the always-visible fallback). When SMTP is configured (`get_smtp_config()`
  non-None), `_send_budget_alert_emails()` emails the over-threshold categories via
  stdlib `smtplib` (`notify.send_budget_alert_email`, TLS-only as above), deduped to one
  email per category per month through the `budget_alert_log` table
  (`UNIQUE(category, period)` + `INSERT OR IGNORE`; rows are rolled back if the send
  fails so the next load retries). Email is best-effort — failures are logged and never
  break the dashboard render.
- **Dark mode** (`src/templates/base.html`, `src/static/theme.js`): the navbar carries a
  light/dark toggle. A blocking inline (CSP-nonced) script in `base.html`'s `<head>` applies the
  persisted theme (`localStorage["theme"]`) to `<html data-bs-theme>` before paint to
  avoid a flash; `theme.js` handles the toggle click, persistence, and icon swap. Both
  themes resolve through the `--ft-*` tokens in `app.css` (see **Design system** above),
  so dark mode is a token flip rather than per-component overrides. Plotly figures are
  rendered with transparent `paper_bgcolor`/`plot_bgcolor` server-side (`plot_routes.py`,
  `index_routes.py`, embedded via `setup/charts.py:figure_html`) so there is no white box, and `theme.js` `Plotly.relayout`s their
  font/grid colours to match the active theme on load and on toggle (no page reload).

**Undo for deletes:**
- **Soft delete**: `POST /expense/<id>/delete`, `/recurring/<id>/delete` and
  `/budgets/<id>/delete` set `deleted_at` (UTC `YYYY-MM-DD HH:MM:SS`,
  `repository.common.deleted_stamp()`; the clock is `common.utc_now`, which tests
  monkeypatch) instead of deleting. Responses add `id`, `type` and `restore_url` to
  `{"success": true}`. A deleted row is a 404 for edit/delete.
- **Restore**: `POST /expense/<id>/restore`, `/recurring/<id>/restore`,
  `/budgets/<id>/restore` (login + CSRF like every POST; no body needed) clear
  `deleted_at`; 404 when the row is not soft-deleted.
- **Recently deleted**: `GET /deleted` (`templates/deleted_list.html`, navbar link in
  `base.html` for logged-in users) lists deleted rows of all three kinds, newest
  first; `POST /deleted/<kind>/<id>/purge` permanently deletes one soft-deleted row
  (`kind` is `expense` / `recurring` / `budget`; live rows are never purged).
  The Deleted column renders `<time datetime="…Z" data-ft-localtime>` (ISO-8601 UTC via
  `common.deleted_at_iso()`, with `YYYY-MM-DD HH:MM:SS UTC` text as the no-JS fallback
  and title); `static/localtime.js` rewrites it in the viewer's local time zone.
- **Retention**: `repository.trash.RETENTION_DAYS` (30). `trash.purge_expired(now)`
  hard-deletes rows with `deleted_at` older than the cutoff; it probes read-only
  first, so it is cheap when nothing is due. Triggered by
  `trash_routes.purge_expired_quietly()` (logs, never raises) in `create_app()`, on
  `GET /` and on `GET /deleted`.
- **Budget uniqueness**: `UNIQUE(year, category)` also covers deleted rows. Re-adding a
  deleted category (`POST /budgets`) revives that row (same id, new amount,
  `deleted_at` cleared), so restore can never conflict; a stale Undo then gets 404.
- **UI** (`static/undo.js`, loaded by `base.html`): delete buttons carry
  `data-ft-delete` (URL), `data-ft-year`, `data-ft-confirm`, `data-ft-label`; a delegated
  click handler POSTs, swaps the row for an invisible comment-node placeholder and
  shows a Bootstrap toast (`.ft-toast` in `app.css`). Its Undo POSTs `restore_url`
  and puts the same `<tr>` back at the placeholder (no reload: scroll, filters and
  page kept), with a short `.ft-row-restored` highlight (off under
  `prefers-reduced-motion`); it only falls back to a reload if the placeholder is
  gone. Counts/totals on the page are not live-updated on delete or undo. `/deleted` uses
  `data-ft-restore` / `data-ft-purge`. No inline event handlers in this code.

## Docker

- Two-stage `Dockerfile` on `python:3.15-alpine`: the builder installs exactly the
  `uv.lock` versions (`uv export --locked --no-dev` → `pip install --require-hashes`)
  into `/opt/venv`; the runtime stage copies the venv and source, sets
  `PYTHONPATH=/app/src` and `FINANCE_DB_DIR=/app/data`, and serves `main:app` with
  `waitress-serve` on port 7070.
- `docker/entrypoint.py` starts as root, `chown`s `/app/data` to `PUID:PGID` (default
  `appuser` `100:101`) when its owner differs, drops privileges with `os.setuid` (no
  `su-exec`/`gosu`), then `exec`s the command. Under `docker run --user` it execs
  directly with no chown.
- `.dockerignore` excludes `user_config.yaml`; config is supplied at runtime via
  `FINANCE_*` env vars or a read-only bind mount onto `/app/src/cfg/user_config.yaml`.

## CI

GitHub Actions: `ci.yml` — matrix `test` job (Python 3.11/3.12/3.13/3.14/3.15; `ruff check`
+ `ruff format --check` + `mypy src` + `pre-commit run --all-files` + `pytest`
with coverage), a `test-windows` job (`pytest` on Windows, Python 3.13), a `docker-smoke` job (builds the image, runs it with
`FINANCE_ALLOW_REMOTE=true` and env-var admin credentials, and probes `/healthz` and
`/login` from the host through the published port), an `e2e` job (Playwright browser tests via
`pytest -m e2e`, traces/screenshots uploaded on failure), and a `coverage-publish` job
(coverage comment on PRs + README coverage-block commit, titled `[skip ci]` so it
starts no CI run of its own; CodeQL still checks it). Never write that
marker (or `[ci skip]`, `[no ci]`) in another commit's message, even to describe it:
GitHub then skips CI for that commit too.
