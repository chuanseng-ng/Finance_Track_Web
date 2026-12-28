# Changelog

The most recent versions. Planned work is in [ROADMAP.md](../ROADMAP.md).

| Version | Description | Changes |
| :-----: | :---------: | :-----: |
| V5.6 | Lists on phones | The expense list shows each expense as two lines on narrow screens (item and amount, then date, category and location); tapping a row opens Edit; a count and SGD total for the current filter; no ID column; filters apply on change; compact icon Edit/Delete buttons; select text no longer runs under the drop-down arrow |
| V5.5 | Income page | `/income` lists the current salary and every past one (newest first) with an optional **Employer** (migration v6 `salary.employer`); Add a Salary moved there from the dashboard; salaries can be edited (amount, currency, employer) |
| V5.4 | UX quick wins | Adding an expense shows a toast and refreshes the totals, donut and budget bars in place (Item and Cost clear; Date defaults to today); Item/Location take any characters (max 100); currency drop-downs remember the last choice; the category is remembered and suggested from the item name; budget figures show the real percentage as `SGD 155.57 of 150.00 (103.7%)`; category totals under the donut; an empty-state card; navbar Logout; notices show on the page they belong to; toasts replace `alert()` pop-ups |
| V5.3 | Category list | Category fields are drop-downs of a fixed list (migration v5 `categories`, seeded from existing data); the server refuses unlisted categories; **Admin > Categories** adds, renames (cascading to every row) and removes unused ones; the Excel import adds the categories it uses |
| V5.2 | Strict Content-Security-Policy | Nonce-based `script-src` with no `'unsafe-inline'`/`'unsafe-eval'` and `script-src-attr 'none'`; page scripts and inline handlers moved to `static/*.js`; Plotly figures embedded as JSON and drawn by `static/plots.js`; e2e fails on any CSP violation |
| V5.1 | Undo for deletes | Soft delete (`deleted_at`, migration v4) for expenses, recurring expenses and budgets; Undo toast after a delete; `/deleted` "Recently deleted" page with Restore / Delete permanently; automatic purge after 30 days |
| V5.0 | Refined-fintech design system | Custom `static/css/app.css` with `--ft-*` design tokens (light/dark) re-mapping Bootstrap variables, Space Grotesk + Inter fonts, emerald accent, hero metrics; `_macros.html` form macros dedupe the dashboard quick-add forms; inline styles extracted to classes |
| V4.9 | Phase 4 Dark mode | Shared `base.html` layout for all templates, navbar light/dark toggle persisted in `localStorage` via `static/theme.js`, transparent theme-aware Plotly charts |
| V4.4 | Phase 3 Engineering / CI | Consolidated CI workflow (Python 3.10/3.11/3.12), `pyproject.toml` as sole dependency source, strict `mypy` across `src/`, `pre-commit` hooks, real-SQLite integration tests replacing route-layer mocks |
