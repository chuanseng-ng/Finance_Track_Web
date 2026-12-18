# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

A Flask web app for personal finance tracking: daily expenses, monthly recurring
expenses, salary-based remaining spending power, and Plotly expense graphs.
Data is stored in per-year SQLite database files.

## Repository layout

Application source lives under `src/`. Modules import each other as top-level
packages (`from routes...`, `from setup...`, `from db_import...`), so the app
must run with `src/` as the working directory / on `sys.path`. The active
development branch is `main`; the `src/` migration is complete.

## Commands

A root `Makefile` wraps the workflows below (run via Git Bash/WSL on Windows; native
on Linux/CI). `make help` lists targets: `install`, `hooks`, `lint`, `format`,
`typecheck`, `test`, `precommit`, `ci` (all checks), `run`, `docker-build`,
`docker-run`, `clean`. `make ci` reproduces the CI `test` job locally. The raw
commands below remain canonical.

Run the app (from `src/`):
- `flask run` — serves the app (Flask app object is `app` in `src/main.py`)
- `python main.py` — runs directly; `FLASK_DEBUG=True` enables debug mode

Tests (from repo root):
- `pytest tests -v --cov` — full suite with coverage
- `pytest tests/routes/test_expense_routes.py::test_add_expense_success` — single test

Lint:
- `ruff check` and `ruff format --check` — primary linters used in CI
- `mypy src` — strict type checking (configured in `pyproject.toml`)

Docker:
- `docker build -t finance-track-web .`
- `docker run -p 7070:7070 finance-track-web`

Dependencies: `pyproject.toml` is the single source of truth. Install all runtime +
dev packages with `pip install -e .[dev]` (or `uv sync --extra dev`).

## Architecture

- **App factory**: `src/main.py:create_app()` builds the Flask app, sets a random
  session secret, and registers blueprints.
- **Blueprints**: `routes/__init__.py:register_blueprints()` registers the
  `expense`, `recurring`, `salary`, `plot`, `index`, `budget`, `export`, and `health` blueprints.
  The `admin` blueprint (`routes/admin_routes.py`) is registered separately under `/admin`.
  The `index` blueprint also hosts the `/expenses` list view (`GET /expenses`).
- **Repository layer** (`src/repository/`): the only place SQL is written for
  routes. It owns **year routing** (which `expenses_{year}.db` a row lives in, from its
  date via `common.year_of()` or an explicit year; missing files read as empty and are
  never created by reads), **cross-year reads** (via `query_multi_year`, below), and the
  **money boundary** (write functions take dollars and call `to_cents()`; reads return
  dollars). Modules: `expenses` (add/delete, filtered list, categories, `month_summary`,
  category/daily/monthly/range totals, admin date-range read, and the single edit path
  `edit_expense()` + `parse_edit_fields()` with one whitelist, `EDITABLE_COLUMNS`, used by
  both `POST /expense/<id>/edit` and `POST /admin/edit_table`; it re-converts on
  price/currency change and moves a row across year files on a cross-year date edit),
  `recurring`, `salary`, `budgets` (incl. the `budget_alert_log` dedupe), `system`
  (health probe), and `common.active_rows()` (the one "active in date range" query
  shared by recurring and salary). Errors: `RecordNotFound` / `InvalidEdit` /
  `ConversionFailed` (in `repository/errors.py`), which routes map to 404 / 400 / 502.
  Routes validate input, call currency conversion and the repository, and render.
  Tests that need to fail a DB call patch the repository module's `get_db` / `read_db` /
  `query_multi_year` (e.g. `repository.expenses.read_db`).
- **Data layer** (`setup/setup_db.py`): raw `sqlite3` (no ORM). One DB file per year,
  `expenses_{year}.db`, created in `data/` (overridable via `FINANCE_DB_DIR`).
  `get_db(year)` is the write path: it opens (creating if absent) the file. The one-time
  setup — `CREATE TABLE IF NOT EXISTS` for `expenses`, `recurring_expenses`, `salary`,
  `budgets`, `budget_alert_log`, `PRAGMA journal_mode = WAL` (persistent in the file) and
  `setup/migrations.py:apply_migrations(conn)` — runs **once per file per process**,
  cached by resolved path + file identity (dev, inode); a file that disappears or comes
  back at `user_version` 0 is set up again (`reset_init_cache()` clears it). Every
  connection still gets `PRAGMA busy_timeout = 5000`. `read_db(year)` / `open_read_db`
  open an existing file read-only (`mode=ro`), migrating a legacy file once first; a
  missing file yields an empty in-memory DB. `query_multi_year(years, build)` ATTACHes
  existing year files read-only under `y{year}` in batches of 9 (SQLite's 10-ATTACH
  limit) and `UNION ALL`s one SELECT per year; `list_known_years()` scans `data/`.
  `apply_migrations()` reads `PRAGMA user_version` first and takes the `BEGIN IMMEDIATE`
  write lock only when a migration is pending.
- **Data safety**: keep the data dir on a **local volume** — WAL mode on SMB/CIFS/NFS
  shares can corrupt the DB. Back up a running instance with
  `sqlite3 expenses_YYYY.db ".backup out.db"` (per year file), not a file copy (which can
  miss the `-wal` contents or catch a write mid-way). See README "Data safety".
- **Money model**: all money is stored as **integer cents** (not floats), so sums are
  exact. `setup/money.py` centralizes conversion: `to_cents()` (Decimal, `ROUND_HALF_UP`)
  on every write bind; `from_cents()` / `rows_money_to_dollars()` on read. Conversion
  happens at the **repository boundary** (`src/repository/`) — aggregates (summed in
  cents) and list rows are converted back to dollars before reaching routes/templates, so templates and Plotly figures work in dollars and
  need no per-value markup. Money columns are `price`, `price_sgd`, `ori_price`, `amount`,
  `ori_amount`, `monthly_amount` (column names unchanged; `MONEY_COLUMNS` in `money.py`).
  `budget_alert_log.threshold` is a percent, not money, and is excluded. Migration
  `MIGRATIONS[1]` (target_version 2, `setup/migrations.py`) converted legacy `REAL` dollar
  rows ×100. The frozen `CREATE TABLE` statements in `get_db()` stay `REAL` (the schema is
  evolved by migrations, not by editing those statements).
- **Currency conversion**: `setup/setup_stg.py:cfg_setup()` loads
  `cfg/user_config.yaml`. `convert_to_sgd()` calls exchangerate-api.com. If no
  API key is set and `error_bypass` is true, prices are stored as-is (treated as SGD).
  YAML config is read through `setup/config.py:load_yaml_config(path)`, which re-parses
  only when the file's (mtime, size) changes (`clear_config_cache()` for tests), so edits
  apply without a restart. `setup_stg.get_api_url()` is memoized on the same key;
  `reload=True` forces a re-read. Routes call `get_api_url()` on demand rather than reading
  a module-level `API_URL` at import time.
- **Legacy import**: `db_import/db_import.py:update_database_from_excel()` parses
  an Excel workbook (a `Recurring` sheet plus per-month sheets) with pandas and
  inserts rows, deduplicating by `category` + `item` + `location`.
- **Admin panel**: session-based auth (`session["admin_logged_in"]`). Credentials
  come from env vars or `cfg/user_config.yaml` via `admin_routes.get_admin_credentials()`
  (cached on the file's mtime/size, so YAML edits apply without a restart). `edit_table`
  reads via `repository.expenses.expenses_between()` (read-only) and applies edits
  through `repository.expenses.edit_expense()` — the same whitelist/validation as the
  expense list; the grid posts one JSON `{id, fields}` edit per row.
- **Logging**: modules use `logging.getLogger(__name__)`; nothing configures logging at
  import time. `main.configure_logging()` (called by `create_app()`) runs
  `basicConfig(level=WARNING)` (a no-op if handlers exist) and sets the app's own
  packages (`main`, `setup`, `routes`, `repository`, `db_import`) to INFO. Route error
  handlers use `logger.exception()` and catch specific exceptions, not `Exception`.
- **Templates**: Jinja2 templates in `src/templates/`, Bootstrap 5 + custom design
  system. All pages extend `templates/base.html`, which holds the shared `<head>`
  (Bootstrap CDN, Google Fonts, `static/css/app.css`), navbar (with the dark-mode
  toggle) and script includes; child templates override the `title`, `head_extra`,
  `nav_links`, `content`, and `scripts` blocks. `templates/_macros.html` provides the
  shared `field` and `quick_add_card` form macros used by the dashboard's quick-add
  cards (`{% from "_macros.html" import field, quick_add_card %}`). Static assets live
  in `src/static/` (served at `/static`).
- **Design system** (`src/static/css/app.css`): a "refined-fintech" theme layered on
  Bootstrap. It defines `--ft-*` design tokens (color, shadow, radii) per theme, keyed
  on `data-bs-theme` (light/dark), then re-points Bootstrap's own `--bs-*` variables
  (e.g. `--bs-primary`, `--bs-success`, `--bs-body-bg`, fonts) at those tokens so
  existing utility classes inherit the brand with no markup churn. Palette: slate/ink
  base with a single emerald accent (`#059669` light / `#34d399` dark); Space Grotesk
  display + Inter body; tabular-figure hero metrics (`.metric-label` / `.metric-value`).
  Prefer extending tokens/components here over adding inline `style=` attributes.

## Configuration

`src/cfg/user_config.yaml` holds the exchange-rate API key and admin
username/password — treat it as sensitive. `user_config_copy.yaml` is the
template. Keys: `api_key`, `error_bypass`, `admin_username`, `admin_password_hash`
(werkzeug hash; generate with `python -m setup.config` from `src/`),
`admin_password` (deprecated plaintext fallback), `allow_remote` (bool, default `false`), `budget_alert_threshold` (percent, default
`90`), and the optional email-alert keys `smtp_host`, `smtp_port`, `smtp_user`,
`smtp_password`, `smtp_from`, `alert_email_to` (email is disabled unless both
`smtp_host` and `alert_email_to` are set).

**Env overrides and startup checks** (`src/setup/config.py`): env vars win over the
YAML — `FINANCE_ALLOW_REMOTE`, `FINANCE_ADMIN_USERNAME`, `FINANCE_ADMIN_PASSWORD_HASH`
(preferred) / `FINANCE_ADMIN_PASSWORD` (plaintext, deprecated). `get_admin_credentials()`
still returns `(username, password_hash)`; a plaintext password is hashed once and cached
in `admin_routes._CREDENTIALS_CACHE`, keyed on the config file's `(mtime_ns, size)` plus
the env vars, so YAML edits still apply without a restart. `create_app()` calls
`log_startup_warnings()`: warns when `allow_remote` is false and `/.dockerenv` exists,
when admin credentials are unset, and logs an error if `FINANCE_DB_DIR` isn't writable.
`main.py` sets the `setup` logger to INFO because `routes/expense_routes.py` sets the root
logger to ERROR on import.

**Security layers (Phase 0 hardening):**
- The app binds to localhost-only by default (`allow_remote: false`). Set
  `allow_remote: true` in `user_config.yaml` to allow LAN/network access.
  **Docker gotcha:** under the `false` default the `setup/auth.py` localhost
  guard 403s any source IP that isn't `127.0.0.1`/`::1`. A published port
  (`-p 7070:7070`) delivers host traffic from the Docker bridge gateway
  (`172.17.0.x`), so every route — including `/healthz` and `/login` — 403s
  from the host while the container still reports *healthy* (its `HEALTHCHECK`
  probes from `127.0.0.1` inside the container). Set `-e FINANCE_ALLOW_REMOTE=true`
  (or `allow_remote: true`) to reach the app through a published port. The guard's
  403 has a plain-text explanation and logs each rejected IP once.
- **Docker image:** dependencies install from `uv.lock` (`uv export --locked` →
  `pip install --require-hashes`); `user_config.yaml` is in `.dockerignore`, so config
  is supplied at runtime (env vars or a read-only bind mount). The container starts as
  root; `docker/entrypoint.py` chowns `/app/data` to `PUID:PGID` (default `appuser`
  100:101) when needed, then drops privileges with `os.setuid` (no `su-exec`). Under
  `docker run --user` it execs the command directly.
- All routes (except `/login` and `/admin/login`) require an authenticated
  session (`session["logged_in"]`). The login gate at `/login` uses the same
  `admin_username` / `admin_password` credentials — no separate app user.
  Logging in via `/admin/login` also sets this flag (no double login required).
- CSRF protection is provided by `flask-wtf` (`CSRFProtect`). HTML forms include
  a hidden `csrf_token` field; JSON `fetch` calls send `X-CSRFToken` via the
  `<meta name="csrf-token">` tag in the page head.
- A stable `FLASK_SECRET_KEY` env var is recommended in networked deployments;
  the `os.urandom` fallback invalidates sessions and CSRF tokens on restart.

**Phase 1 routes (Core UX):**
- `GET /expenses` — filterable, paginated expense list (`year`, `month`, `category`, `q`).
- `POST /expense/<id>/edit` — inline edit with column whitelist (`EDITABLE_COLUMNS` in `repository/expenses.py`).
- `POST /expense/<id>/delete` — delete a single expense row.
- `GET /budgets` — per-category monthly budget list; `POST /budgets` upserts; `POST /budgets/<id>/delete` removes.
- `GET /plot_category_breakdown` — Plotly donut of spending by category; also embedded on the dashboard.
- `GET /export` — CSV or XLSX download of the filtered expense table (`format=csv|xlsx`).

**Phase 2 changes (Data & Correctness):**
- **Multi-year ATTACH**: dashboard recurring/salary lookups and the custom-range plot use
  `get_multi_year_db(list_known_years())` to query across all `expenses_{year}.db` files
  in one `UNION ALL` query instead of a Python loop. Writes remain single-year.
- **Migration runner**: `setup/migrations.py:apply_migrations(conn)` is called inside
  `get_db()` after table creation. It advances `PRAGMA user_version` forward-only using
  `BEGIN IMMEDIATE`. Ships with an empty `MIGRATIONS` list; future schema changes append
  `(target_version, sql)` tuples to that list.
- **`/healthz`**: `src/routes/health_routes.py` — probes the current year's DB and returns
  `{"status":"ok"}` / 200 or `{"status":"error"}` / 503. Exempted from the login gate via
  `_EXEMPT_ENDPOINTS` in `setup/auth.py`. The Dockerfile adds a matching `HEALTHCHECK`.
- **Hot-reloadable config**: `setup_stg.get_api_url(reload=True)` re-reads
  `user_config.yaml` without a process restart; `admin_routes.get_admin_credentials()`
  re-reads it whenever the file's mtime/size changes. Tests should patch these accessors, not the old module-level constants.

**Phase 3 changes (Engineering / CI):**
- **Dependency manifests**: `pyproject.toml` is the sole source of truth.
  `requirements.txt` and `environment.yml` were removed. Install with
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

**Phase 4 changes (Features):**
- **Multi-currency display**: the dashboard shows per-currency subtotals under
  the SGD total (hidden when only SGD is in play). The expense list collapses
  the old `Price | Currency | SGD` columns into a single `Amount` cell of the
  form `<price> <currency> → SGD <sgd>`. The category-breakdown donut hover
  tooltip lists per-currency contributions per slice.
- **Salary schema**: `salary` now has `ori_amount` and `currency` columns
  (added via `MIGRATIONS[0]`, target_version 1, in `src/setup/migrations.py`).
  Legacy pre-Phase-4 rows have `NULL` for both and are treated as SGD-only.
  `POST /add_salary` writes all three values.
- **Recurring expense management** (`src/routes/recurring_routes.py`): `GET /recurring`
  renders an "Active Recurring Expenses" panel (`templates/recurring_list.html`) listing
  rows across all known years. `POST /recurring/<id>/edit` and `POST /recurring/<id>/delete`
  take `year` in the JSON body to locate the row's `expenses_{year}.db` file. `start_date`
  is immutable (it pins the DB file); all other fields are editable. A recurring row stores
  `ori_price` (raw total entered) and `price_sgd` (monthly-amortized SGD = total ÷ inclusive
  month span, or the full total when open-ended), so editing the amount, currency, or
  end_date re-runs conversion and re-amortizes via the shared `_compute_monthly_sgd()`
  helper. A cleared end_date is stored as `''` (not `NULL`) so the dashboard filter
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
  stdlib `smtplib` (`notify.send_budget_alert_email`), deduped to one email per category
  per month through the `budget_alert_log` table (`UNIQUE(category, period)` +
  `INSERT OR IGNORE`; rows are rolled back if the send fails so the next load retries).
  Email is best-effort — failures are logged and never break the dashboard render.
- **Dark mode** (`src/templates/base.html`, `src/static/theme.js`): the navbar carries a
  light/dark toggle. A blocking inline script in `base.html`'s `<head>` applies the
  persisted theme (`localStorage["theme"]`) to `<html data-bs-theme>` before paint to
  avoid a flash; `theme.js` handles the toggle click, persistence, and icon swap. Both
  themes resolve through the `--ft-*` tokens in `app.css` (see **Design system** above),
  so dark mode is a token flip rather than per-component overrides. Plotly figures are
  rendered with transparent `paper_bgcolor`/`plot_bgcolor` server-side (`plot_routes.py`,
  `index_routes.py`) so there is no white box, and `theme.js` `Plotly.relayout`s their
  font/grid colours to match the active theme on load and on toggle (no page reload).

## CI

GitHub Actions: `ci.yml` — matrix `test` job (Python 3.10–3.13; `ruff check`
+ `ruff format --check` + `mypy src` + `pre-commit run --all-files` + `pytest`
with coverage), a `docker-smoke` job (builds the image, runs it with
`FINANCE_ALLOW_REMOTE=true` and probes `/healthz` and `/login` from the host), and a
`coverage-publish` job (coverage comment on PRs, Codacy
upload + README badge commit on `main`). The old `pylint.yml`,
`python-package-conda.yml`, and `python-code-cov.yml` workflows were merged into
`ci.yml` in Phase 3 PR1.
