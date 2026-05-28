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

Run the app (from `src/`):
- `flask run` — serves the app (Flask app object is `app` in `src/main.py`)
- `python main.py` — runs directly; `FLASK_DEBUG=True` enables debug mode

Tests (from repo root):
- `pytest tests -v --cov` — full suite with coverage
- `pytest tests/routes/test_expense_routes.py::test_add_expense_success` — single test

Lint:
- `ruff check` and `ruff format` — primary linters used in CI
- pylint is also configured (`.pylintrc` disables `line-too-long`)

Docker:
- `docker build -t finance-track-web .`
- `docker run -p 7070:7070 finance-track-web`

Dependencies: `environment.yml` (conda) or `requirements.txt` (pip) — both include all
required packages including `pandas`, `pyyaml`, and `openpyxl`.

## Architecture

- **App factory**: `src/main.py:create_app()` builds the Flask app, sets a random
  session secret, and registers blueprints.
- **Blueprints**: `routes/__init__.py:register_blueprints()` registers the
  `expense`, `recurring`, `salary`, `plot`, `index`, `budget`, and `export` blueprints.
  The `admin` blueprint (`routes/admin_routes.py`) is registered separately under `/admin`.
  The `index` blueprint also hosts the `/expenses` list view (`GET /expenses`).
- **Data layer**: raw `sqlite3` (no ORM). One DB file per year, `expenses_{year}.db`,
  created in the working directory. `setup/setup_db.py:get_db(year)` opens the
  connection and creates the `expenses`, `recurring_expenses`, `salary`, and `budgets`
  tables if absent. Routes derive the year from a record's date and pick the DB
  accordingly; multi-year queries (e.g. custom plots) loop over yearly DBs.
- **Currency conversion**: `setup/setup_stg.py:cfg_setup()` loads
  `cfg/user_config.yaml`. `convert_to_sgd()` calls exchangerate-api.com. If no
  API key is set and `error_bypass` is true, `API_URL` is `None` and prices are
  stored as-is (treated as SGD); routes branch on `if API_URL`.
- **Legacy import**: `db_import/db_import.py:update_database_from_excel()` parses
  an Excel workbook (a `Recurring` sheet plus per-month sheets) with pandas and
  inserts rows, deduplicating by `category` + `item` + `location`.
- **Admin panel**: session-based auth (`session["admin_logged_in"]`). Credentials
  come from `cfg/user_config.yaml`; the password is hashed at import time with
  werkzeug. `edit_table` whitelists updatable columns to prevent SQL injection.
- **Templates**: Jinja2 templates in `src/templates/`, Bootstrap-based UI.

## Configuration

`src/cfg/user_config.yaml` holds the exchange-rate API key and admin
username/password — treat it as sensitive. `user_config_copy.yaml` is the
template. Keys: `api_key`, `error_bypass`, `admin_username`, `admin_password`,
`allow_remote` (bool, default `false`).

**Security layers (Phase 0 hardening):**
- The app binds to localhost-only by default (`allow_remote: false`). Set
  `allow_remote: true` in `user_config.yaml` to allow LAN/network access.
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
- `POST /expense/<id>/edit` — inline edit with column whitelist (`_ALLOWED_EDIT_COLUMNS` in `expense_routes.py`).
- `POST /expense/<id>/delete` — delete a single expense row.
- `GET /budgets` — per-category monthly budget list; `POST /budgets` upserts; `POST /budgets/<id>/delete` removes.
- `GET /plot_category_breakdown` — Plotly donut of spending by category; also embedded on the dashboard.
- `GET /export` — CSV or XLSX download of the filtered expense table (`format=csv|xlsx`).

## CI

GitHub Actions: `pylint.yml` (ruff, on `main`), `python-code-cov.yml` (ruff +
pytest + coverage, on `main` and PRs; auto-commits coverage badge to README on
the triggering branch), `python-package-conda.yml` (ruff + pytest, on `main`).
