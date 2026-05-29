# Roadmap

Phased enhancement plan for `Finance_Track_Web`. Items within each phase are roughly
ordered by priority. Phases are independent — items from later phases can be pulled
forward if they're high-value and low-effort.

---

## Phase 0 — Hardening ~~(near-term)~~ (shipped V4.1)

These are correctness or security gaps that should be addressed before the app is
exposed to any shared or networked environment.

- ~~**App-wide authentication** — only `/admin` is currently protected. Any user who
  can reach the app can POST expenses, recurring entries, and salary records. Add a
  lightweight login gate to the main UI (or restrict to localhost-only by default with
  a documented flag to open it up).~~

- ~~**CSRF protection** — HTML forms and the JavaScript `fetch` calls on the index page
  have no CSRF tokens. Add [Flask-WTF](https://flask-wtf.readthedocs.io/) (WTForms
  with CSRF middleware) to all state-mutating endpoints.~~

- ~~**Currency conversion error handling** — `convert_to_sgd()` can return `None` (API
  error, unknown currency code). Currently the caller stores `NULL` as `price_sgd`,
  which silently breaks every `SUM(price_sgd)` query. Return an error response to the
  client instead, or fall back to the raw price with a UI warning.~~

- ~~**Currency code validation** — no validation that the submitted `currency` field is
  a valid ISO 4217 code. An unknown code causes a silent API failure (see above).
  Validate against a whitelist or the API's supported list before attempting conversion.~~

- ~~**Remove hardcoded admin fallback credentials** — `admin_routes.py` falls back to
  `adm1n` / `securepassw1rd` if the config file is missing. This makes the admin panel
  accessible with known credentials on a fresh install. Require config or raise a clear
  startup error instead.~~

---

## Phase 1 — Core UX (shipped V4.2)

- ~~**Edit and delete expenses from the main UI** — currently only the admin panel allows
  edits (and only for a subset of columns). Add inline edit/delete rows to the daily
  expense view so normal use doesn't require admin access.~~

- ~~**Expense list with search, filter, and pagination** — the index page only shows
  totals. Add a tabular view of expenses for the current month with filter by category
  and pagination for large datasets.~~

- ~~**Per-category breakdown** — pie chart or stacked bar on the dashboard showing
  spending split by category for the current month/year.~~

- ~~**Budget management** — let users set a monthly budget per category. Show a
  progress bar on the dashboard (e.g. 80 % of Food budget used).~~

- ~~**CSV/Excel export** — export the filtered expense table to CSV or Excel for
  offline analysis.~~

---

## Phase 2 — Data & Correctness ~~(near-term)~~ (shipped V4.3)

- ~~**Reconsider per-year SQLite-file split** — cross-year queries (custom plot, salary
  records) loop over yearly `.db` files, which complicates every multi-year operation.
  Consider consolidating into a single `expenses.db` or using SQLite ATTACH for
  cross-year reads.~~

- ~~**Schema migrations** — there is no migration mechanism. Adding or renaming a column
  requires manual intervention. Introduce [Alembic](https://alembic.sqlalchemy.org/)
  or a minimal hand-rolled migration loader.~~

- ~~**Move config reads off import time** — `API_URL`, `ADMIN_USERNAME`, and
  `ADMIN_PASSWORD_HASH` are computed once at module import. A config change requires
  a full app restart to take effect. Move these into app-context or `before_request`
  initialization so they can be reloaded without restarting.~~

- ~~**`/healthz` endpoint** — add a simple liveness check endpoint that returns
  `{"status": "ok"}` and optionally verifies DB connectivity. Useful for Docker
  healthchecks and monitoring.~~

- ~~**Recurring expense multi-year handling** — a recurring expense whose `start_date`
  is in year Y is stored only in `expenses_Y.db`. If its `end_date` spans into year
  Y+1, the index page (which only queries the current year's DB) will not include it
  correctly. Fix the recurrence resolution to query across relevant years.~~

---

## Phase 3 — Engineering / CI ~~(near-term)~~ (shipped V4.4)

- ~~**Consolidate CI workflows** — three workflows all trigger on `main` and all run
  ruff + pytest (`pylint.yml`, `python-package-conda.yml`, `python-code-cov.yml`).
  Merge into a single workflow with a matrix covering Python 3.10/3.11/3.12, keeping
  the coverage reporting step in one place.~~

- ~~**Reconcile dependency manifests** — `requirements.txt`, `environment.yml`, and
  `pyproject.toml` diverge: `requirements.txt` pins dev tools (`pylint`, `ruff`) that
  belong only in `[dev]`; `environment.yml` has no pins; `pyproject.toml` has no
  version pins on several packages. Align them: `pyproject.toml` is the source of
  truth; `requirements.txt` is generated from it; `environment.yml` is replaced by a
  `conda` lockfile or removed.~~

- ~~**Type hints + mypy** — the codebase has no type annotations. Add `mypy` (strict
  mode, incrementally) and annotate public function signatures. This catches the
  `Optional[float]` propagation bug from `convert_to_sgd` statically.~~

- ~~**Pre-commit hooks** — add a `.pre-commit-config.yaml` running ruff, ruff-format,
  and mypy so these gates run locally before push, not only in CI.~~

- ~~**Integration tests for DB layer** — current tests mock `get_db`. Add a small set of
  tests that exercise real SQLite in `tmp_path` to catch schema changes and query
  correctness issues that mocks miss.~~

---

## Phase 4 — Features

- ~~**Multi-currency display** — the UI always shows "SGD". Show the original currency
  and amount alongside the SGD total (e.g. "¥8,000 → SGD 80.00").~~ (shipped V4.5)

- ~~**Recurring expense editing and end-date UI** — there is no UI to set an end date
  on an existing recurring expense or to edit its amount when it changes. Add an
  "Active Recurring Expenses" management panel.~~ (shipped V4.6)

- ~~**Budget alerts / notifications** — send a browser notification (or email if SMTP is
  configured) when spending in a category exceeds its budget threshold for the month.~~ (shipped V4.8)

- ~~**Mobile-friendly navigation** — the Bootstrap navbar lacks a hamburger toggler for
  small screens, so the nav collapses and becomes inaccessible on mobile. Add
  `data-bs-toggle="collapse"` and the corresponding toggler button.~~ (shipped V4.7)

- ~~**Dark mode** — toggle between Bootstrap's light and dark themes, persisted in
  `localStorage`.~~ (shipped V4.9)
