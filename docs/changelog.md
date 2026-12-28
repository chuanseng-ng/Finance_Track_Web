# Changelog

The most recent versions. Planned work is in [ROADMAP.md](../ROADMAP.md).

| Version | Description | Changes |
| :-----: | :---------: | :-----: |
| V5.3 | Category list | Category fields are drop-downs of a fixed list (migration v5 `categories`, seeded from existing data); the server refuses unlisted categories; **Admin > Categories** adds, renames (cascading to every row) and removes unused ones; the Excel import adds the categories it uses |
| V5.2 | Strict Content-Security-Policy | Nonce-based `script-src` with no `'unsafe-inline'`/`'unsafe-eval'` and `script-src-attr 'none'`; page scripts and inline handlers moved to `static/*.js`; Plotly figures embedded as JSON and drawn by `static/plots.js`; e2e fails on any CSP violation |
| V5.1 | Undo for deletes | Soft delete (`deleted_at`, migration v4) for expenses, recurring expenses and budgets; Undo toast after a delete; `/deleted` "Recently deleted" page with Restore / Delete permanently; automatic purge after 30 days |
| V5.0 | Refined-fintech design system | Custom `static/css/app.css` with `--ft-*` design tokens (light/dark) re-mapping Bootstrap variables, Space Grotesk + Inter fonts, emerald accent, hero metrics; `_macros.html` form macros dedupe the dashboard quick-add forms; inline styles extracted to classes |
| V4.9 | Phase 4 Dark mode | Shared `base.html` layout for all templates, navbar light/dark toggle persisted in `localStorage` via `static/theme.js`, transparent theme-aware Plotly charts |
| V4.4 | Phase 3 Engineering / CI | Consolidated CI workflow (Python 3.10/3.11/3.12), `pyproject.toml` as sole dependency source, strict `mypy` across `src/`, `pre-commit` hooks, real-SQLite integration tests replacing route-layer mocks |
