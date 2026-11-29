# Southbank Homewares – margin by fulfilment location

A margin analytics platform for **Southbank Homewares**, a fictional Melbourne homewares
brand selling through Shopify and Amazon AU. It answers one question:

> **What is the margin by fulfilment location (Melbourne, Brisbane, Amazon FBA) after COGS,
> channel fees and labour?**

All data is synthetic (1 Jan – 30 Jun 2026). Every figure in the dashboard is tested
against the client's Xero P&L at month × location × account before it is shown.

## Screenshots

**Overview – finance view (all locations)**

![Overview, founder](docs/screenshots/01_overview_founder.png)

**Overview – Melbourne manager (only Melbourne data reaches the page)**

![Overview, ops.melbourne](docs/screenshots/02_overview_ops_melbourne.png)

**Reconciliation to Xero and payroll (finance only)**

![Reconciliation](docs/screenshots/03_reconciliation.png)

**Gross profit by product**

![Products](docs/screenshots/04_products.png)

**Phone (390px)**

<img src="docs/screenshots/05_mobile.png" alt="Dashboard on a phone" width="300">

## How it works

| Layer | What it does |
|---|---|
| `data/raw/` | Raw exports: Shopify, Stripe, Amazon settlement, Deputy timesheets, payroll (read-only) |
| `models/staging/` | One model per source: explicit casts, Melbourne dates, duplicates removed |
| `models/intermediate/` | Business rules: sales events, channel fees, labour cost per shift |
| `models/marts/core/` | Star schema: `fct_sales`, `fct_channel_fees`, `fct_labour_shifts` + dimensions |
| `models/marts/reporting/` | `rpt_pnl_lines` (Xero grain) and the Xero / payroll reconciliations |
| `dashboard/app.py` | Streamlit + Altair dashboard on the marts |

- **Stack:** DuckDB (local warehouse), dbt (`dbt-duckdb`), Streamlit, Altair. SQL is kept
  portable to Azure SQL Database: database-specific functions live in `macros/` with
  `duckdb__` and `sqlserver__` versions.
- **Reconciliation is enforced by dbt tests,** not checked by eye. `dbt build` fails if any
  P&L line differs from Xero and is not covered by an approved exception
  (`seeds/reconciliation_exceptions.csv`). Open and explained differences are documented
  in [docs/reconciliation_issues.md](docs/reconciliation_issues.md).
- **Access by location:** `config/access.json` maps demo users to a role and locations.
  Rows are filtered in SQL before anything is displayed. The user switch in the sidebar is
  a demo, not authentication.

## Run it

Windows PowerShell, from the repo root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Build the warehouse (data/warehouse.duckdb) and run all tests
$env:DBT_PROFILES_DIR = "."
dbt build

# Start the dashboard on http://localhost:8501
streamlit run dashboard/app.py
```

Choose a demo user in the sidebar: `founder` (finance, all locations), `ops.melbourne` or
`ops.brisbane` (manager, one location).

The dashboard opens the DuckDB file read-only for each query, so you can rerun `dbt build`
while it is open.

## Refresh the screenshots

```powershell
pip install -r requirements-dev.txt
# Optional: install the browser somewhere other than the default (e.g. another drive)
$env:PLAYWRIGHT_BROWSERS_PATH = "D:\ms-playwright"
python -m playwright install chromium

python scripts/take_screenshots.py
```

The script starts the dashboard if it is not already running on :8501 and saves the PNGs to
`docs/screenshots/`. It fails if Streamlit shows an error, or if the Melbourne manager's page
mentions another location.

## More

- [docs/DECISIONS.md](docs/DECISIONS.md) – corrections made during the build, and why
- [docs/reconciliation_issues.md](docs/reconciliation_issues.md) – differences from Xero and their status
- [docs/data_profile.md](docs/data_profile.md) – profile of the raw exports
