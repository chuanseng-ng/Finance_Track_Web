# Architecture

A single Flask process serves server-rendered pages (Jinja2 + Bootstrap) and a
few JSON endpoints. All data is in one SQLite file accessed with raw `sqlite3`
(no ORM).

## Layers

```mermaid
flowchart TB
    subgraph Browser
        T["Jinja2 pages<br/>Bootstrap 5 + static/css/app.css"]
        JS["static/*.js<br/>dashboard · plots · undo · theme"]
    end

    subgraph Flask["Flask app — create_app() in src/main.py"]
        direction TB
        GU["Request guards<br/>localhost guard → login gate → CSRF<br/>(setup/auth.py, flask-wtf)"]
        BP["Blueprints (src/routes/)<br/>index · expense · recurring · salary · budget<br/>plot · export · trash · health · vendor · auth · admin"]
        SV["Services (src/setup/)<br/>currency (setup_stg) · charts · notify · money"]
        RP["Repository (src/repository/)<br/>expenses · recurring · salary · budgets · trash · system"]
        DBL["DB access (setup/setup_db.py)<br/>get_db · migrations · legacy merge"]
        HD["Response headers<br/>CSP nonce, security headers"]
    end

    DB[("data/finance.db<br/>SQLite, WAL mode")]

    T & JS --> GU --> BP
    BP --> SV
    BP --> RP --> DBL --> DB
    BP --> HD --> T
```

| Layer | Location | Responsibility |
| --- | --- | --- |
| App factory | `src/main.py` | Builds the app, loads config, registers guards, CSRF, CSP and blueprints |
| Routes | `src/routes/` | One blueprint per feature; parse input, call the repository, render templates |
| Repository | `src/repository/` | Every SQL statement; converts dollars ↔ cents at the boundary |
| Setup / services | `src/setup/` | DB connection and migrations, money helpers, config and currency, auth, login rate limit, email, charts, CSP |
| Templates | `src/templates/` | `base.html` layout; `_macros.html` form macros; one template per page |
| Static | `src/static/` | `css/app.css` design system, page scripts, Plotly renderer |

## Project layout

```text
Finance_Track_Web/
├── src/                  # Application root (run from here)
│   ├── main.py           # App factory (create_app) + entry point
│   ├── routes/           # Flask blueprints
│   ├── repository/       # Data access: all SQL, cents <-> dollars
│   ├── setup/            # DB, migrations, money, config, auth, email, CSP, charts
│   ├── db_import/        # Legacy Excel import
│   ├── templates/        # Jinja2 templates
│   ├── static/           # CSS design system and page scripts
│   └── cfg/              # user_config.yaml (gitignored, sensitive)
├── tests/                # pytest suite mirroring src/ (+ tests/e2e browser tests)
├── docs/                 # This documentation
├── data/                 # finance.db (gitignored)
├── docker/entrypoint.py  # Container entrypoint (data-dir chown, privilege drop)
├── Dockerfile
├── Makefile
├── pyproject.toml        # Dependencies and tool config (single source of truth)
└── uv.lock               # Pinned versions used by the Docker build
```

Modules import each other as top-level packages (`from routes...`,
`from setup...`), so the app must run with `src/` as the working directory or on
`sys.path`.

## A request, end to end

Adding an expense from the dashboard:

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant G as Guards
    participant R as expense_routes
    participant C as setup_stg
    participant X as exchangerate-api.com
    participant P as repository.expenses
    participant D as finance.db

    B->>G: POST /add_expense (JSON + X-CSRFToken)
    G->>G: localhost? logged in? CSRF valid?
    G->>R: pass
    R->>C: convert_to_sgd(price, currency)
    alt rate cached (6h) or currency is the home currency
        C-->>R: home-currency amount
    else
        C->>X: GET latest rates
        X-->>C: rates
        C-->>R: home-currency amount
    end
    R->>P: add(expense in dollars)
    P->>D: INSERT … (integer cents)
    R-->>B: JSON result
    B->>B: refresh totals
```

Without an API key and with `error_bypass: true`, the conversion step returns
the amount unchanged and it is stored as the home currency.

## Data model

```mermaid
erDiagram
    expenses {
        int id PK
        text date "YYYY-MM-DD"
        text category
        text item
        text location
        int price "cents, original currency"
        text currency
        int price_sgd "cents"
        text deleted_at "NULL = live"
    }
    recurring_expenses {
        int id PK
        text start_date
        text end_date "empty = open-ended"
        text category
        text item
        text location
        int ori_price "cents per month, as entered"
        text currency
        int price_sgd "cents per month"
        text deleted_at
    }
    salary {
        int id PK
        text start_date
        text end_date
        int amount "cents, home currency"
        int ori_amount "cents"
        text currency
    }
    budgets {
        int id PK
        int year
        text category
        int monthly_amount "cents"
        text deleted_at
    }
    budget_alert_log {
        int id PK
        text category
        text period "YYYY-MM"
        real threshold "percent"
        text sent_at
    }
    schema_meta {
        text key PK
        text value
    }
    categories {
        int id PK
        text name "unique, case-insensitive"
    }
    budgets ||--o{ expenses : "category + year"
    budgets ||--o{ budget_alert_log : "one email per category per month"
```

The relationships are logical (matched on `category` and date); there are no
foreign keys. `categories` is the list the category drop-downs offer; the server
refuses a new or changed category that is not on it (case-insensitive), and an
admin manages it under **Admin > Categories**.

## Money model

All money columns hold **integer cents**, so sums are exact.
`setup/money.py` converts at the edge: `to_cents()` (Decimal, `ROUND_HALF_UP`)
on every write, `from_cents()` on every read. Routes, templates and Plotly
figures only ever see dollars.

```mermaid
flowchart LR
    S["Salary this month<br/>(by days in force)"] --> BAL(("Balance"))
    E["Expenses dated<br/>this month"] --> SP["Month's spending"]
    RC["Recurring costs active<br/>this month<br/>(per month)"] --> SP
    SP -->|"subtract"| BAL
```

A recurring cost is always an amount **per month**: as entered (`ori_price`) and in
the home currency (`price_sgd`), with or without an end date. When a salary starts, ends or
changes mid-month, each salary counts for the days it applies.

## Schema migrations

`get_db()` creates any missing tables, then `apply_migrations()` advances SQLite's
`PRAGMA user_version` one step at a time. Migrations are forward-only and run
under `BEGIN IMMEDIATE`; when the file is already at the head version, no write
lock is taken.

```mermaid
flowchart LR
    v0((v0)) -->|"salary currency columns"| v1((v1))
    v1 -->|"dollars → integer cents<br/>(guarded)"| v2((v2))
    v2 -->|"schema_meta money_unit = cents"| v3((v3))
    v3 -->|"deleted_at soft delete"| v4((v4))
    v4 -->|"category list"| v5((v5))
    v5 -->|"salary employer"| v6((v6))
    v6 -->|"recurring cost per month<br/>(guarded)"| v7((v7))
```

To change the schema, append a `(target_version, step)` tuple to `MIGRATIONS` in
`src/setup/migrations.py`; never edit the `CREATE TABLE` statements in
`get_db()`. The cents migration refuses to run when it cannot tell whether a
table holds dollars or cents, so a damaged or hand-edited file fails loudly
instead of being multiplied by 100 twice.

## Security layers

```mermaid
flowchart LR
    REQ([Request]) --> L{"Source is localhost<br/>or allow_remote?"}
    L -- no --> F1[403]
    L -- yes --> A{"Logged in?<br/>(except login pages,<br/>/healthz, static files)"}
    A -- no --> LOGIN["Redirect to /login<br/>(rate-limited: 5 failures / 5 min)"]
    A -- yes --> C{"Unsafe method:<br/>CSRF token valid?"}
    C -- no --> F2[400]
    C -- yes --> H[Handler]
    H --> RESP["Response + strict CSP<br/>(per-request nonce)"]
```

Hardening in place:

- **Accounts:** each has its own database file, chosen from the signed session in
  one place (`setup_db.db_path()`); every request checks that the account is still
  on and its password unchanged.
- **Login:** hashed admin password, per-IP rate limit (5 failures in 5 minutes
  → 429; behind a reverse proxy the client IP comes from `X-Forwarded-For` only
  when `trusted_proxies` is set, see [Remote access](remote-access.md)),
  open-redirect guard, session reset on login, `SameSite=Lax` cookies with
  a 12-hour lifetime.
- **Browser:** strict Content-Security-Policy with a per-request nonce; no
  `'unsafe-inline'`/`'unsafe-eval'`, inline event handlers and `style=` attributes
  blocked; CSRF tokens on every form and `fetch`.
- **Input and output:** admin-only `.xlsx` upload (10 MB cap); CSV/XLSX export
  escapes spreadsheet formulas; editable columns are whitelisted; years limited to
  2000 through next year.
- **Data access:** GET requests open the database read-only; SMTP alerts are
  TLS-only; exchange rates are cached for 6 hours.
- **Container:** config supplied at runtime (never baked into the image), runs as
  an unprivileged user, lock-file-pinned dependencies.

See [Development › Content-Security-Policy](development.md#content-security-policy)
for the rules templates must follow, and [SECURITY.md](../SECURITY.md) for
reporting vulnerabilities.
