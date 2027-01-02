# Configuration

Settings come from two places. Environment variables win over the YAML file,
which makes containers easy to configure without baking secrets into an image.

```mermaid
flowchart LR
    ENV["Environment variables<br/>FINANCE_*, FLASK_SECRET_KEY"] -->|"wins"| CFG{{"Effective setting"}}
    YAML["src/cfg/user_config.yaml"] -->|"fallback"| CFG
    DEF["Built-in defaults"] -->|"last resort"| CFG
```

API key and admin credentials are re-read from the YAML without a restart
(`setup_stg.get_api_url(reload=True)`, `admin_routes.get_admin_credentials(reload=True)`).

## `user_config.yaml`

1. Copy the template:

   ```sh
   cp src/cfg/user_config_copy.yaml src/cfg/user_config.yaml
   ```

2. Edit `src/cfg/user_config.yaml`:

   ```yaml
   # Personal API key from exchangerate-api.com (leave empty to skip conversion)
   api_key: ""

   # If true and api_key is empty, prices are stored as-is (treated as the home currency)
   error_bypass: True

   # Admin panel credentials. Store a hash, not the password:
   #   cd src && python -m setup.config     # prompts, prints the hash
   admin_username: ""
   admin_password_hash: ""   # quote it, e.g. "scrypt:32768:8:1$..."
   # admin_password: ""      # deprecated plaintext fallback (logs a warning)

   # Optional everyday login for the app only (cannot open the admin panel).
   # Hash it the same way. Leave both empty to use the admin login everywhere.
   app_username: ""
   app_password_hash: ""

   # Allow non-localhost access (needed behind a published Docker port)
   allow_remote: false

   # Reverse proxies in front of the app (0-5). 0 = none (default). See
   # docs/remote-access.md before raising it.
   trusted_proxies: 0

   # Budget alert threshold (percent of budget) that triggers a dashboard alert
   budget_alert_threshold: 90

   # Optional: the time zone "today" and "this month" are measured in (an IANA
   # name). Leave empty to follow each browser's own time zone.
   timezone: ""

   # Optional email alerts — leave smtp_host empty to disable email (the in-page
   # banner and browser notification still work). Email needs smtp_host + alert_email_to.
   smtp_host: ""
   smtp_port: 587
   smtp_user: ""
   smtp_password: ""
   smtp_from: ""
   alert_email_to: ""
   ```

> [!WARNING]
> `user_config.yaml` holds credentials. It is gitignored (do not commit it) and
> excluded from Docker builds (`.dockerignore`), so it never ends up in an image
> layer.

| Key | Default | Purpose |
| --- | --- | --- |
| `api_key` | empty | [exchangerate-api.com](https://www.exchangerate-api.com/) key for converting to the [home currency](#home-currency) |
| `error_bypass` | `true` | With no key, store amounts as entered (treated as the home currency) instead of failing |
| `admin_username` / `admin_password_hash` | empty | The admin login: the admin panel (raw table edits, Excel import, purge), and the app too |
| `app_username` / `app_password_hash` | empty | Optional everyday login for the app only; it cannot open the admin panel. Leave empty to use the admin login for everything |
| `allow_remote` | `false` | Answer requests from other machines (required behind a published Docker port) |
| `trusted_proxies` | `0` | Number of reverse proxies whose `X-Forwarded-For`/`-Proto` to trust (0-5); see [Remote access](remote-access.md) |
| `budget_alert_threshold` | `90` | Percent of a category budget that raises an alert |
| `timezone` | empty | IANA time zone (e.g. `Asia/Singapore`) for "today" and "this month". Empty: the browser's own zone, else `Asia/Singapore`. See [Time zone](#time-zone) |
| `smtp_*`, `alert_email_to` | empty | Optional budget-alert emails (TLS only); off unless `smtp_host` and `alert_email_to` are set |

## Environment variables

| Variable | Overrides | Notes |
| --- | --- | --- |
| `FINANCE_ALLOW_REMOTE` | `allow_remote` | `true`/`false` |
| `FINANCE_TRUSTED_PROXIES` | `trusted_proxies` | `0`-`5`; anything else counts as `0` (logged) |
| `FINANCE_ADMIN_USERNAME` | `admin_username` | |
| `FINANCE_ADMIN_PASSWORD_HASH` | `admin_password_hash` | werkzeug hash from `python -m setup.config` |
| `FINANCE_ADMIN_PASSWORD` | `admin_password` | plaintext, deprecated |
| `FINANCE_APP_USERNAME` | `app_username` | |
| `FINANCE_APP_PASSWORD_HASH` | `app_password_hash` | werkzeug hash; no plaintext form |
| `FINANCE_TIMEZONE` | `timezone` | IANA name such as `Asia/Singapore`; an unknown name is logged and ignored |
| `FINANCE_DB_DIR` | data directory | default `data/` (`/app/data` in Docker) |
| `FLASK_SECRET_KEY` | — | fixed value keeps sessions across restarts (random otherwise) |
| `FINANCE_SECURE_COOKIES` | — | `true` sets the cookie `Secure` flag (use behind HTTPS). Then the app works **only** at its `https://` address: over plain `http://` (e.g. the LAN IP) every login fails with "That didn't go through" |
| `PUID` / `PGID` | — | Docker only: uid/gid the app runs as (default `100`/`101`) |

Set `FLASK_SECRET_KEY` for any long-running deployment. Without it a random key
is generated at each start, which logs everyone out and invalidates open forms
(CSRF tokens).

At startup the app logs a warning when admin credentials are unset, when
`allow_remote` is false inside a container, and an error when the data
directory is not writable.

## Accounts

The two logins in the configuration, the admin and the optional everyday user, share
one set of data. To give someone data of their own, add them under
**Admin > Accounts** with a username and a first password; they can change it under
**More > Change password**. Resetting a password, or turning an account off, signs the
person out everywhere. Turning an account off keeps its data.

Each account's data is a separate database file, `users/<id>/finance.db` in the data
directory, so the app never shows one person's rows to another, the admin included.
The files are not encrypted: whoever can read the data directory can read them. There
is no reset by email; the admin sets a new password.

Under **More > Settings** each person manages their own categories and Excel imports,
chooses their home currency before adding the first amount, and sets the address their
budget alerts are emailed to. Emails need `smtp_host` in the configuration;
`alert_email_to` is only for the two configured logins. Accounts cannot open the rest of
the admin pages.

To delete someone's data for good, turn the account off, stop the app, and delete
their folder. `sqlite3 data/accounts.db "SELECT id, username FROM accounts"` shows
which folder is whose.

## Home currency

Totals, budgets, charts, alerts and exports are counted in one home currency: SGD
unless you choose another. An admin chooses it under **Admin > Home currency**,
before the first amount is saved. From the first expense, recurring cost, salary or
budget on (recently deleted ones included) it is locked, because changing it would
give every saved amount a different value. Databases from earlier versions stay in SGD.

Amounts keep two decimals in every currency. The database columns keep their names
(`price_sgd`), but exports name the column after the currency (`price_usd`).

## Time zone

The server's clock is often UTC (Docker, a NAS), which is eight hours behind
Singapore: on its own it would keep showing last month until 8 am on the 1st.
So the app measures "today" and "this month" (the dashboard month, budget
progress, default years, which salary and recurring rows are current) in the
user's time zone, chosen in this order:

1. `FINANCE_TIMEZONE`, or `timezone` in `user_config.yaml`, when set;
2. the browser's own time zone, which every page tells the server in a small
   `ft_tz` cookie (if a page was drawn in another zone it reloads once);
3. `Asia/Singapore`.

**Admin > Dashboard** shows the zone in use and where it came from. Set
`timezone` if several devices in different zones should agree on one.

## Budget alerts

```mermaid
flowchart LR
    D["Dashboard opened"] --> Q{"Category spend this month<br/>≥ threshold % of budget?"}
    Q -- no --> N[Nothing]
    Q -- yes --> BAN["Red banner on the dashboard"]
    Q -- yes --> WN["Browser notification<br/>(once per browser session)"]
    Q -- "yes, SMTP configured" --> EM["Email<br/>(once per category per month)"]
```

Emails are deduplicated through the `budget_alert_log` table. If sending fails,
nothing is recorded, so the next dashboard load tries again; a failure never
breaks the page.
