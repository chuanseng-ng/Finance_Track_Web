# Development

## Setup

> **Tip:** common workflows are also wrapped as `make` targets — `make install`,
> `make lint`, `make test`, `make ci`, `make run`, `make docker-build`, etc. Run
> `make help` to list them. On Windows, run these through Git Bash or WSL (`make`
> is not native to Windows); the raw commands below remain the canonical reference.

**Install dependencies (pick one):**

```sh
# pip (includes dev dependencies)
pip install -e .[dev]

# uv (alternative)
uv sync --extra dev
```

**Development setup (first time):**

```sh
pre-commit install
```

**Run the app from `src/`:**

```sh
cd src
flask run
```

Or directly:

```sh
cd src
python main.py          # Set FLASK_DEBUG=True for debug mode
```

App is available at [http://localhost:5000](http://localhost:5000).

## Tests & lint

Run from the repo root:

```sh
pytest tests -v --cov                                          # full suite with coverage
pytest tests/routes/test_expense_routes.py::test_add_expense_success  # single test

ruff check        # lint
ruff format       # format
```

### End-to-end browser tests

`tests/e2e/` drives the real app in Chromium with Playwright. The tests are
deselected by default (`-m 'not e2e'` in `pyproject.toml`); run them explicitly:

```sh
python -m playwright install chromium     # once (add --with-deps on a fresh Linux box)
pytest -m e2e tests/e2e                    # or: make e2e
```

The app runs in-process on a free localhost port with a temporary data
directory and no exchange-rate key, so nothing touches your real data. Any CSP
violation fails the test. Two optional variables help in sandboxes without
internet access:

| Variable | Effect |
| --- | --- |
| `E2E_CHROMIUM_PATH` | Launch this Chromium binary instead of Playwright's download |
| `E2E_CDN_DIR` | A `node_modules`-style folder with `bootstrap`, `jquery`, `datatables.net` and `datatables.net-dt`; CDN requests are served from it (Google Fonts get empty CSS) |

## Content-Security-Policy

Every response carries a strict CSP (`src/setup/security_headers.py`):

```
frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none';
script-src 'self' 'nonce-<per-request>' https://cdn.jsdelivr.net https://code.jquery.com https://cdn.datatables.net;
script-src-attr 'none';
style-src 'self' 'nonce-<per-request>' https://cdn.jsdelivr.net https://cdn.datatables.net;
style-src-attr 'none'
```

When adding JavaScript to a template:

- Put page logic in a file under `src/static/` and load it with
  `<script src="{{ url_for('static', filename='my_page.js') }}"></script>`.
- Never use inline event handlers (`onclick=`, `onchange=`, `onsubmit=`, ...) or
  `javascript:` URLs; they are blocked. Give the element an `id` or `data-*`
  attribute and bind it with `addEventListener` (see `static/undo.js`).
- A script that genuinely has to be inline (like the blocking theme bootstrap in
  `base.html`'s `<head>`) needs `nonce="{{ csp_nonce() }}"`.
- Pass server data to JS as data attributes or a
  `<script type="application/json">` block (not executed, so not subject to CSP).
- Plotly charts: render with `setup.charts.figure_html(fig)` (not `fig.to_html()`),
  and set `{% set needs_plotly = true %}` in the template; `static/plots.js` draws them.
- A script from a new CDN needs its origin in `SCRIPT_CDN_ORIGINS`.

When adding styles: use a class in `src/static/css/app.css`. `style="..."`
attributes and `<style>` elements without the nonce are blocked. For a value known
only at render time (a percentage, a size), put it in a `data-*` attribute and set
it from the page's static script (`el.style.width = ...` is allowed). A stylesheet
from a new CDN needs its origin in `STYLE_CDN_ORIGINS`.

The e2e suite fails any test that triggers a CSP violation.

## Translations

The app is written in English and translated with
[Flask-Babel](https://python-babel.github.io/flask-babel/). Mark every text a
person reads, so that it can be translated:

| Where | How |
| --- | --- |
| Templates | `{{ _("Save") }}`, `{{ _("Spent in %(month)s", month=m) }}`, `{% trans %}…{% pluralize %}…{% endtrans %}` |
| Python | `gettext("…")`, `ngettext("…", "…", n)`; `lazy_gettext("…")` for module constants |
| `static/*.js` | `t('Saved.')`, `t('{item} deleted.', {item: name})`, plus the same text in `JS_MESSAGES` in `setup/i18n.py` |

Write whole sentences with placeholders, because other languages order words
differently. Write a percent sign as `%%` in templates. Do not call `gettext`
inside an f-string: on Python 3.11 Babel does not find the text there. What the user typed
(items, locations, category names) is never translated, and log messages stay
in English. `tests/setup/test_i18n.py` fails when a page shows text that was
not marked.

The catalogs live in `src/translations/<code>/LC_MESSAGES/`: `messages.po` is the
text to edit, `messages.mo` its compiled form, and both are committed. After
changing a marked text:

```bash
make translations   # adds new texts to the catalogs, drops unused ones
# fill in the empty msgstr entries in messages.po
make translations   # compiles them
```

The tests fail while a text is missing a translation or `messages.mo` is out of
date. To add a language, run
`pybabel extract -F babel.cfg -k lazy_gettext --no-location -o messages.pot .` and
`pybabel init -i messages.pot -d src/translations -l <code>`, fill in
`messages.po`, and add the code and the language's own name to `LANGUAGES` in
`setup/i18n.py`.

## CI pipeline

Every push and pull request runs `.github/workflows/ci.yml`:

```mermaid
flowchart LR
    PUSH([push / pull request]) --> T & W & DS & E
    subgraph T["test (Python 3.11 → 3.15)"]
        direction TB
        T1[ruff check + format] --> T2[mypy --strict] --> T3[pre-commit] --> T4[pytest + coverage]
    end
    W["test-windows<br/>pytest on Windows"]
    DS["docker-smoke<br/>build image, probe /healthz + /login"]
    E["e2e<br/>Playwright in Chromium"]
    T --> CP["coverage-publish<br/>PR comment ·<br/>README coverage block"]
```

`make ci` reproduces the `test` job locally. Third-party actions are pinned to
commit SHAs.
