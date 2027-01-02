# AGENTS.md

Guidance for AI coding agents (and humans) working in this repository. It is the
short, tool-neutral version; [`CLAUDE.md`](CLAUDE.md) has the full architecture
notes, and [`docs/`](docs/) has the user-facing guides. Keep all three in step
when you change behaviour.

## Project

Finance Track Web: a Flask app for personal finance tracking, for one person or a household with
separate accounts
(daily and recurring expenses, salary, budgets with alerts, Plotly charts,
CSV/XLSX export). Data lives in one SQLite file, `data/finance.db`. It is
usually self-hosted in Docker, often on a NAS.

- Python **3.11+** (CI tests 3.11 to 3.15 on Linux, 3.13 on Windows). Flask, raw `sqlite3` (no ORM),
  Jinja2 + Bootstrap 5, Plotly, waitress in production.
- `pyproject.toml` is the single dependency source, pinned by `uv.lock`.

## Layout

| Path | What lives there |
| --- | --- |
| `src/main.py` | App factory `create_app()`; the WSGI object is `main:app` |
| `src/routes/` | Flask blueprints: validate input, call the repository, render |
| `src/repository/` | **All SQL** used by routes, year scoping, dollars ↔ cents |
| `src/setup/` | DB connection and migrations, money helpers, config, auth, login rate limit, CSP, email, charts |
| `src/db_import/` | Excel (`.xlsx`) import |
| `src/templates/`, `src/static/` | Jinja templates (all extend `base.html`), CSS design system, page JS |
| `src/cfg/user_config_copy.yaml` | Config template (the real `user_config.yaml` is gitignored) |
| `tests/` | pytest suite; `tests/e2e/` holds Playwright browser tests |
| `docker/entrypoint.py`, `Dockerfile` | Container image and entrypoint |
| `docs/` | Architecture, configuration, deployment, remote access, data, development, changelog |

Modules import each other as top-level packages (`from routes...`,
`from setup...`), so the app runs with **`src/` on `sys.path`**: run it from
`src/`, or set `PYTHONPATH=src`. `tests/conftest.py` sets this up for the tests.

## Setup and commands

```sh
pip install -e .[dev]          # or: uv sync --extra dev
pre-commit install             # optional: run the hooks on every commit
```

| Task | Command (from the repo root unless noted) |
| --- | --- |
| Run the app | `cd src && flask run` or `cd src && python main.py` |
| Tests | `pytest tests` (`make test` adds coverage) |
| One test | `pytest tests/routes/test_expense_routes.py::test_add_expense_success` |
| Browser tests | `pytest -m e2e tests/e2e` (`make e2e`; needs `python -m playwright install chromium`) |
| Lint | `ruff check` and `ruff format --check` |
| Types | `mypy src` (strict) |
| Hooks | `pre-commit run --all-files` |
| Everything CI's test job runs | `make ci` |
| Docker image | `docker build -t finance-track-web .` |

The browser tests are excluded from a plain `pytest` run (`-m 'not e2e'` in
`pyproject.toml`). The `Makefile` needs a POSIX shell (Git Bash or WSL on
Windows); the raw commands work anywhere.

## Before you commit

Run these and make them pass; CI runs the same, plus a Docker smoke test and
the browser tests:

```sh
ruff check && ruff format --check && mypy src && pytest tests
```

- Add or update tests with every behaviour change. Route tests use a **real
  SQLite file in `tmp_path`** (the `tmp_db_dir`, `app` and `client` fixtures in
  `tests/conftest.py`; seed helpers in `tests/routes/conftest.py`). Do not mock
  the database layer to make a test pass.
- Route tests never call the exchange-rate API: the autouse
  `no_currency_conversion` fixture in `tests/routes/conftest.py` patches it out.
- Never skip, delete or weaken a test to get green.
- After changing dependencies in `pyproject.toml`, run `uv lock`: the Docker
  build uses `uv export --locked` and fails on a stale lock file.

## Rules that keep the app correct

- **SQL only in `src/repository/`.** Routes call repository functions; they do
  not open connections or write queries.
- **No hard-coded `SGD`** in labels or comparisons: use `home_currency()`
  (`setup/home_currency.py`, also a Jinja global). Names with `sgd`, such as
  `price_sgd`, mean the home currency.
- **Text is translatable.** Mark everything a person reads: `_("...")` /
  `{% trans %}` in templates, `gettext` / `ngettext` in Python, `t('...')` in page
  scripts (also listed in `JS_MESSAGES`, `setup/i18n.py`). Use placeholders and
  plural forms, not joined-up pieces. Then run `make translations`, translate
  the empty entries in `src/translations/*/LC_MESSAGES/messages.po`, and run it
  again. `tests/setup/test_i18n.py` fails otherwise.
- **One database file per person.** `setup_db.db_path()` picks it from the session;
  never build a path to `finance.db` or cache a person's data outside the request.
- **Money is integer cents** in the database. Convert with `setup/money.py`
  (`to_cents()` on write, `from_cents()` / `rows_money_to_dollars()` on read)
  at the repository boundary; templates and charts work in dollars. Never store
  floats.
- **Soft delete.** Every read of `expenses`, `recurring_expenses` and `budgets`
  must filter `deleted_at IS NULL` (`repository.common.LIVE` /
  `live_where(...)`); only `repository.trash` reads deleted rows.
- **Read vs write connections.** Read-only handlers use `read_db()` (opens the
  file read-only and never creates it); writes use `get_db()` /
  `db_connection()` (all in `setup/setup_db.py`).
- **Schema changes are new migrations.** Append to `MIGRATIONS` in
  `src/setup/migrations.py`; never edit existing migrations or the
  `CREATE TABLE` statements.
- **Years** from any input (query string, JSON, a date) go through
  `setup_db.validate_year()`.
- **"Today" comes from `setup/clock.py`** (`clock.now()` / `clock.today()`, in the
  user's time zone), never `datetime.now()` / `date.today()`: the server clock is
  often UTC.
- **Categories come from a fixed list** (`categories` table,
  `repository/categories.py`). Writes check a category with
  `categories.canonical()`; tests add the categories they use first
  (`ensure_category` in `tests/routes/conftest.py` and `tests/e2e/ui.py`).
- **Editable columns are whitelisted** (`EDITABLE_COLUMNS` in
  `repository/expenses.py`); never build SQL from user-supplied column names.
- **Logging:** `logging.getLogger(__name__)`; catch specific exceptions and use
  `logger.exception()` in error handlers. Never log secrets.

## Security rules

- **Never read, print, edit or commit `src/cfg/user_config.yaml`** or any
  `.env` file: they hold the admin password hash, API keys and SMTP
  credentials. Use `user_config_copy.yaml` for the key layout. Claude Code is
  blocked from it by `.claude/settings.json`; other agents must follow the same
  rule. Do not put real secrets in code, tests, docs or commit messages.
- **Strict Content-Security-Policy** (`setup/security_headers.py`): no
  `'unsafe-inline'` or `'unsafe-eval'`.
  - No inline `<script>` without `nonce="{{ csp_nonce() }}"`, no `on*=`
    handlers and no `javascript:` URLs. Page logic goes in
    `src/static/<page>.js` with `addEventListener`.
  - No `style=` attributes or un-nonced `<style>`: add classes to
    `src/static/css/app.css`, and pass runtime values in `data-*` attributes.
  - Render Plotly figures with `setup/charts.py:figure_html()`, never
    `fig.to_html()`.
  - A CSP violation fails the browser tests.
- **CSRF** is on for every form (`csrf_token` field) and `fetch`
  (`X-CSRFToken` header from the `csrf-token` meta tag).
- Do not weaken the localhost guard (`allow_remote`), the login gate, the login
  rate limit, `trusted_proxies` handling or the cookie settings without an
  explicit request. See `docs/remote-access.md`.

## Conventions

- Format and lint with ruff (88-character lines, rules in `pyproject.toml`);
  type every public function (`mypy --strict`).
- Use the `--ft-*` design tokens and existing components in `app.css` for UI
  work; both light and dark themes must work. Show money with the Jinja
  `money` filter (`4,626.20`), but keep values that JS or forms read back
  (`data-*`, input values) as plain `"%.2f"`.
- Keep changes focused. Update `docs/` and `CLAUDE.md` when you change
  behaviour, configuration or commands, and add a line to
  `docs/changelog.md` for user-visible features.
- Do not edit the coverage block between the
  `<!-- Pytest Coverage Comment:Begin -->` / `End` markers in `README.md`: CI
  rewrites it, and pushes an "Update coverage in README" commit to PR branches.
- Work on a branch from `main` and open a pull request; do not push to `main`.
