# Personal Web Finance Track

[![CI](https://github.com/chuanseng-ng/Finance_Track_Web/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/chuanseng-ng/Finance_Track_Web/actions/workflows/ci.yml)
[![CodeQL](https://github.com/chuanseng-ng/Finance_Track_Web/actions/workflows/github-code-scanning/codeql/badge.svg?branch=main)](https://github.com/chuanseng-ng/Finance_Track_Web/security/code-scanning)
[![Codacy Code Quality](https://app.codacy.com/project/badge/Grade/4ae04aa0ae404916b1c52a7d53557f07)](https://app.codacy.com/gh/chuanseng-ng/Finance_Track_Web/dashboard?utm_source=gh&utm_medium=referral&utm_content=&utm_campaign=Badge_grade)
[![Codacy Coverage](https://app.codacy.com/project/badge/Coverage/4ae04aa0ae404916b1c52a7d53557f07)](https://app.codacy.com/gh/chuanseng-ng/Finance_Track_Web/dashboard?utm_source=gh&utm_medium=referral&utm_content=&utm_campaign=Badge_coverage)
![Python 3.11–3.15](https://img.shields.io/badge/python-3.11%E2%80%933.15-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-SQLite-059669?logo=flask&logoColor=white)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A self-hosted personal finance tracker built with Flask and SQLite. Log daily
and recurring expenses in any currency, see how much of your salary is left this
month, set per-category budgets, and explore your spending in interactive charts.

<!-- markdownlint-disable MD033 -->
<p align="center">
  <img src="docs/images/dashboard-light.png" alt="Dashboard: monthly spending, balance, category donut and budget progress" width="49%">
  <img src="docs/images/dashboard-dark.png" alt="The same dashboard in dark mode" width="49%">
</p>

<details>
<summary>More screenshots</summary>

**Expense list**: filter by year, month, category or text; edit, delete and export in place.

<img src="docs/images/expenses.png" alt="Expense list with filters, export buttons and inline edit/delete">

**Budgets**: one monthly limit per category and year.

<img src="docs/images/budgets.png" alt="Budget management page">

</details>
<!-- markdownlint-enable MD033 -->

## Features at a glance

| | Feature | What it does |
| :-: | --- | --- |
| 💸 | **Expenses** | Daily entries with automatic conversion to SGD ([exchangerate-api.com](https://www.exchangerate-api.com/)); searchable, filterable list with inline edit |
| 🔁 | **Recurring costs** | Subscriptions and bills, spread evenly over their months and counted in each month's totals |
| 💰 | **Spending power** | Salary minus this month's spending = what you have left |
| 🎯 | **Budgets** | Monthly limit per category, progress bars, dashboard alert (plus optional browser notification and email) (default 90%) |
| 📊 | **Charts** | Monthly, yearly and custom-range graphs and a category donut (Plotly, works offline) |
| ↩️ | **Undo** | Every delete can be undone; a *Recently deleted* page keeps rows for 30 days |
| 📤 | **Import / export** | CSV and XLSX export of any filtered view; one-off import from a legacy Excel workbook |
| 🌗 | **Light & dark** | Custom Bootstrap design system with a persisted theme toggle |
| 🛡️ | **Secure by default** | Login with a hashed password, CSRF protection, strict nonce-based CSP, localhost-only unless enabled |
| 🐳 | **Docker / NAS** | Two-stage image, health check, env-var config; guide for Synology NAS |

## How it works

```mermaid
flowchart LR
    U([Browser]) -->|HTTP| G
    subgraph App["Flask app (src/main.py)"]
        direction LR
        G["Guards<br/>localhost · login · CSRF · CSP"] --> R["Blueprints<br/>expenses · recurring · salary<br/>budgets · plots · export · admin"]
        R --> D["Repository layer<br/>SQL · cents ↔ dollars"]
    end
    D --> DB[("SQLite<br/>data/finance.db")]
    R -. "currency conversion<br/>(cached 6h)" .-> X[[exchangerate-api.com]]
    R -. "budget alerts<br/>(optional)" .-> M[[SMTP server]]
```

Money is stored as **integer cents**, all years live in **one SQLite file**, and
schema changes are applied by a **forward-only migration runner** on startup.
See [Architecture](docs/architecture.md) for the full picture.

## Quick start

**Docker** (recommended):

```sh
docker build -t finance-track-web .
docker run --rm -it finance-track-web python -m setup.config   # prints a password hash
docker run -d --name finance -p 7070:7070 \
  -e FINANCE_ALLOW_REMOTE=true \
  -e FINANCE_ADMIN_USERNAME=admin \
  -e 'FINANCE_ADMIN_PASSWORD_HASH=<hash from above>' \
  -e FLASK_SECRET_KEY="$(openssl rand -hex 32)" \
  -v finance_data:/app/data \
  finance-track-web
```

Open <http://localhost:7070>. Details, permissions and the NAS guide:
[Deployment](docs/deployment.md).

**Local** (Python 3.11+):

```sh
pip install -e .[dev]                                         # or: uv sync --extra dev
cp src/cfg/user_config_copy.yaml src/cfg/user_config.yaml     # then fill it in
cd src && flask run                                           # http://localhost:5000
```

All settings (API key, credentials, alerts, env-var overrides):
[Configuration](docs/configuration.md).

> [!IMPORTANT]
> The app only answers requests from `localhost` by default. Behind a published
> Docker port every request arrives from the Docker bridge and gets **403**, so
> set `FINANCE_ALLOW_REMOTE=true` (or `allow_remote: true`). To reach it from
> outside your home network, use Tailscale or Cloudflare Tunnel, never a bare
> port forward: see [Remote access](docs/remote-access.md).

## Documentation

| Guide | Covers |
| --- | --- |
| [Architecture](docs/architecture.md) | Project layout, request flow, data model, money model, migrations |
| [Configuration](docs/configuration.md) | `user_config.yaml`, environment variables, email alerts |
| [Deployment](docs/deployment.md) | Docker image, volumes and permissions, Synology NAS |
| [Remote access](docs/remote-access.md) | Tailscale, Cloudflare Tunnel + Access (with a Compose file), reverse proxy, `trusted_proxies`, router and firewall checklist |
| [Data & backups](docs/data.md) | Storage, backups and restores, soft delete, upgrading from per-year files |
| [Development](docs/development.md) | Setup, `make` targets, tests (unit and browser), CSP rules, CI pipeline |
| [Changelog](docs/changelog.md) | Version history |
| [Roadmap](ROADMAP.md) · [Security policy](SECURITY.md) | Planned work · reporting vulnerabilities |

## Code coverage

<details>
<summary>Coverage report (updated by CI on every push to <code>main</code>)</summary>

<!-- markdownlint-disable MD033 -->
<!-- Pytest Coverage Comment:Begin -->
<!-- pytest-coverage-comment --><p><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/README.md"><img alt="Coverage" src="https://img.shields.io/badge/Coverage-99%25-brightgreen.svg" /></a></p><details><summary>Coverage Report </summary><table><tr><th>File</th><th>Stmts</th><th>Miss</th><th>Cover</th><th>Missing</th></tr><tbody><tr><td colspan="5"><b>src/db_import</b></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py">db_import.py</a></td><td>400</td><td>31</td><td>92%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L81-L82">81&ndash;82</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L94-L95">94&ndash;95</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L114">114</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L290">290</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L319">319</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L359">359</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L369">369</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L401-L403">401&ndash;403</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L430">430</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L439">439</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L449">449</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L477-L479">477&ndash;479</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L494-L495">494&ndash;495</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L624">624</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L735-L743">735&ndash;743</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L761">761</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L773-L774">773&ndash;774</a></td></tr><tr><td colspan="5"><b>src/routes</b></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/admin_routes.py">admin_routes.py</a></td><td>126</td><td>1</td><td>99%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/admin_routes.py#L150">150</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/budget_routes.py">budget_routes.py</a></td><td>81</td><td>10</td><td>88%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/budget_routes.py#L38-L40">38&ndash;40</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/budget_routes.py#L69-L71">69&ndash;71</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/budget_routes.py#L79">79</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/budget_routes.py#L98-L100">98&ndash;100</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/expense_routes.py">expense_routes.py</a></td><td>109</td><td>7</td><td>94%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/expense_routes.py#L89-L91">89&ndash;91</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/expense_routes.py#L107">107</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/expense_routes.py#L167-L169">167&ndash;169</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/export_routes.py">export_routes.py</a></td><td>62</td><td>4</td><td>94%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/export_routes.py#L59">59</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/export_routes.py#L103-L105">103&ndash;105</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py">index_routes.py</a></td><td>248</td><td>21</td><td>92%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L91">91</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L122">122</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L202-L204">202&ndash;204</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L236-L238">236&ndash;238</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L301-L302">301&ndash;302</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L353">353</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L404-L411">404&ndash;411</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L441-L442">441&ndash;442</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L482-L484">482&ndash;484</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/plot_routes.py">plot_routes.py</a></td><td>87</td><td>3</td><td>97%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/plot_routes.py#L213-L215">213&ndash;215</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py">recurring_routes.py</a></td><td>145</td><td>13</td><td>91%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L135">135</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L146-L147">146&ndash;147</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L162">162</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L175">175</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L179-L181">179&ndash;181</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L189">189</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L192">192</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L208-L210">208&ndash;210</a></td></tr><tr><td colspan="5"><b>src/setup</b></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/setup/money.py">money.py</a></td><td>38</td><td>1</td><td>97%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/setup/money.py#L46">46</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/setup/setup_stg.py">setup_stg.py</a></td><td>103</td><td>2</td><td>98%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/setup/setup_stg.py#L281-L282">281&ndash;282</a></td></tr><tr><td colspan="5"><b>tests</b></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/tests/test_entrypoint.py">test_entrypoint.py</a></td><td>85</td><td>1</td><td>99%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/tests/test_entrypoint.py#L89">89</a></td></tr><tr><td><b>TOTAL</b></td><td><b>6851</b></td><td><b>94</b></td><td><b>99%</b></td><td>&nbsp;</td></tr></tbody></table></details>
<!-- Pytest Coverage Comment:End -->

</details>

## Built with

[Flask](https://flask.palletsprojects.com/) ·
[SQLite](https://sqlite.org/) ·
[Plotly](https://plotly.com/python/) ·
[Bootstrap 5](https://getbootstrap.com/) ·
[pandas](https://pandas.pydata.org/) ·
[exchangerate-api.com](https://www.exchangerate-api.com/) ·
fonts [Space Grotesk](https://fonts.google.com/specimen/Space+Grotesk) and
[Inter](https://fonts.google.com/specimen/Inter)

## License

[MIT](LICENSE)
