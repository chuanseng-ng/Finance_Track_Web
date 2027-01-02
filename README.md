<p align="center">
  <img src="src/static/icons/icon.svg" width="112" height="112" alt="Finance Track icon">
</p>

# Personal Web Finance Track

[![CI](https://github.com/chuanseng-ng/Finance_Track_Web/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/chuanseng-ng/Finance_Track_Web/actions/workflows/ci.yml)
[![CodeQL](https://github.com/chuanseng-ng/Finance_Track_Web/actions/workflows/github-code-scanning/codeql/badge.svg?branch=main)](https://github.com/chuanseng-ng/Finance_Track_Web/security/code-scanning)
![Python 3.11–3.15](https://img.shields.io/badge/python-3.11%E2%80%933.15-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-SQLite-0b5d73?logo=flask&logoColor=white)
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
| 💸 | **Expenses** | Daily entries with automatic conversion to your home currency ([exchangerate-api.com](https://www.exchangerate-api.com/)); searchable, filterable list with inline edit |
| 🔁 | **Recurring costs** | Subscriptions and bills, entered per month and counted in each month's totals and budgets |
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
<!-- pytest-coverage-comment --><p><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/README.md"><img alt="Coverage" src="https://img.shields.io/badge/Coverage-99%25-brightgreen.svg" /></a></p><details><summary>Coverage Report </summary><table><tr><th>File</th><th>Stmts</th><th>Miss</th><th>Cover</th><th>Missing</th></tr><tbody><tr><td colspan="5"><b>src/db_import</b></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py">db_import.py</a></td><td>407</td><td>28</td><td>93%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L85-L86">85&ndash;86</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L98-L99">98&ndash;99</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L118">118</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L308">308</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L337">337</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L377">377</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L387">387</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L419-L421">419&ndash;421</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L448">448</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L457">457</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L467">467</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L495-L497">495&ndash;497</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L512-L513">512&ndash;513</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L637">637</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L746">746</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L749-L753">749&ndash;753</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L771">771</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/db_import/db_import.py#L783-L784">783&ndash;784</a></td></tr><tr><td colspan="5"><b>src/repository</b></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/repository/accounts.py">accounts.py</a></td><td>83</td><td>1</td><td>99%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/repository/accounts.py#L169">169</a></td></tr><tr><td colspan="5"><b>src/routes</b></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/admin_routes.py">admin_routes.py</a></td><td>242</td><td>11</td><td>95%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/admin_routes.py#L182">182</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/admin_routes.py#L348-L351">348&ndash;351</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/admin_routes.py#L361">361</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/admin_routes.py#L367-L368">367&ndash;368</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/admin_routes.py#L414">414</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/admin_routes.py#L421">421</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/admin_routes.py#L457">457</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/auth_routes.py">auth_routes.py</a></td><td>93</td><td>2</td><td>98%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/auth_routes.py#L54">54</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/auth_routes.py#L143">143</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/budget_routes.py">budget_routes.py</a></td><td>99</td><td>10</td><td>90%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/budget_routes.py#L79-L81">79&ndash;81</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/budget_routes.py#L115-L117">115&ndash;117</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/budget_routes.py#L125">125</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/budget_routes.py#L144-L146">144&ndash;146</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/errors.py">errors.py</a></td><td>19</td><td>1</td><td>95%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/errors.py#L52">52</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/expense_routes.py">expense_routes.py</a></td><td>113</td><td>7</td><td>94%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/expense_routes.py#L103-L105">103&ndash;105</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/expense_routes.py#L121">121</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/expense_routes.py#L181-L183">181&ndash;183</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/export_routes.py">export_routes.py</a></td><td>64</td><td>4</td><td>94%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/export_routes.py#L60">60</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/export_routes.py#L109-L111">109&ndash;111</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py">index_routes.py</a></td><td>277</td><td>20</td><td>93%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L233-L235">233&ndash;235</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L300-L302">300&ndash;302</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L367-L368">367&ndash;368</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L397">397</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L433">433</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L497-L506">497&ndash;506</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L546-L547">546&ndash;547</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/index_routes.py#L590-L592">590&ndash;592</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/plot_routes.py">plot_routes.py</a></td><td>95</td><td>3</td><td>97%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/plot_routes.py#L203-L205">203&ndash;205</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py">recurring_routes.py</a></td><td>148</td><td>13</td><td>91%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L142">142</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L161-L162">161&ndash;162</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L178">178</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L191">191</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L197-L199">197&ndash;199</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L207">207</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L210">210</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/recurring_routes.py#L226-L228">226&ndash;228</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/salary_routes.py">salary_routes.py</a></td><td>98</td><td>8</td><td>92%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/salary_routes.py#L109">109</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/salary_routes.py#L136">136</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/salary_routes.py#L146-L148">146&ndash;148</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/routes/salary_routes.py#L158-L160">158&ndash;160</a></td></tr><tr><td colspan="5"><b>src/setup</b></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/setup/clock.py">clock.py</a></td><td>63</td><td>1</td><td>98%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/setup/clock.py#L100">100</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/setup/i18n.py">i18n.py</a></td><td>47</td><td>2</td><td>96%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/setup/i18n.py#L83">83</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/setup/i18n.py#L150">150</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/setup/money.py">money.py</a></td><td>40</td><td>1</td><td>98%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/setup/money.py#L46">46</a></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/setup/setup_stg.py">setup_stg.py</a></td><td>120</td><td>2</td><td>98%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/src/setup/setup_stg.py#L336-L337">336&ndash;337</a></td></tr><tr><td colspan="5"><b>tests</b></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/tests/test_entrypoint.py">test_entrypoint.py</a></td><td>107</td><td>2</td><td>98%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/tests/test_entrypoint.py#L10">10</a>, <a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/tests/test_entrypoint.py#L92">92</a></td></tr><tr><td colspan="5"><b>tests/routes</b></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/tests/routes/test_accessibility.py">test_accessibility.py</a></td><td>51</td><td>1</td><td>98%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/tests/routes/test_accessibility.py#L50">50</a></td></tr><tr><td colspan="5"><b>tests/setup</b></td></tr><tr><td>&nbsp; &nbsp;<a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/tests/setup/test_i18n.py">test_i18n.py</a></td><td>136</td><td>1</td><td>99%</td><td><a href="https://github.com/chuanseng-ng/Finance_Track_Web/blob/main/tests/setup/test_i18n.py#L67">67</a></td></tr><tr><td><b>TOTAL</b></td><td><b>9436</b></td><td><b>118</b></td><td><b>99%</b></td><td>&nbsp;</td></tr></tbody></table></details>
<!-- Pytest Coverage Comment:End -->

</details>

## Built with

[Flask](https://flask.palletsprojects.com/) ·
[SQLite](https://sqlite.org/) ·
[Plotly](https://plotly.com/python/) ·
[Bootstrap 5](https://getbootstrap.com/) ·
[pandas](https://pandas.pydata.org/) ·
[exchangerate-api.com](https://www.exchangerate-api.com/) ·
font [Hanken Grotesk](https://fonts.google.com/specimen/Hanken+Grotesk)

## License

[MIT](LICENSE)
