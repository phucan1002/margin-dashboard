# Decisions

Corrections made to AI-agent output during the build, and why.

| # | What the agent did | What was wrong | What I changed |
|---|---|---|---|
| 1 | Read the Amazon settlement CSV with DuckDB's automatic format detection | DuckDB silently auto-detected the `DD.MM.YYYY` format of `posted-date`. Nothing in the output says which format it chose, so a wrong guess (e.g. day and month swapped) would go unnoticed | Read CSVs as text and parse dates with an explicit format |
| 2 | Summed money columns as `DOUBLE` | Floating-point error: a total came out as `81579.77999999827` | Use `DECIMAL` for money |
| 3 | Tested the macros by running `dbt show --inline` from PowerShell 5.1 | PowerShell 5.1 strips double quotes from arguments passed to programs like `dbt`, so the query dbt ran was not the one written. Found by reading the compiled SQL in the error message | Move the macro checks into a dbt test, `assert_macros_work`, which will also test the Azure SQL macros in Lesson 7 |
| 4 | Laid out the 4 dashboard KPI cards in 4 fixed columns | At ~900px width with the sidebar open, the cards truncated to "$..." and "Rev..." | Cards in a wrapping row with a fixed width (4 across when wide, 2x2 at ~900px, 1 per row on a phone) and shorter labels; full definitions moved to each card's help tooltip |
| 5 | Put the two Overview charts side by side with long one-line titles, "Jan 2026" month labels and a top legend | At ~900px the charts were cramped: titles cut ("Revenue ex GST by m..."), month labels overlapping ("Jan 2026Jun 2026") and legends cut off | Each chart full width; short title plus subtitle; months shown as "Jan", "Feb"...; legend below the bars and wrapping; no legend on the line chart, where lines are labelled directly |
| 6 | Showed "Figures reconcile to the client's Xero P&L (see Reconciliation)" under the P&L table to every user | Managers cannot see the Reconciliation tab, so the sentence pointed them to something that does not exist for them | That sentence is shown to the finance role only |
| 7 | Made the P&L table scroll sideways (to fit a phone) | At ~900px the Total column was hidden until scrolled | Shorter row labels (defined in the caption) and fixed column widths, so the table fits ~440px without scrolling at 900px; it still scrolls on a phone |
| 8 | Labelled every line in the contribution margin chart just above its last point | Melbourne ends just below 0%, so its label sat on the dashed 0% line | Lines ending below zero are labelled under the point, others above |
| 9 | Fitted the P&L table (correction 7) with fixed column widths totalling ~432px, and checked it in a 2,200px-tall headless browser | In a normal window the page's vertical scrollbar takes 10–17px, leaving ~428px, so the Total column was still clipped ("$522,970" lost its last digit). The check missed it twice: the tall window needed no scrollbar, and Playwright hides scrollbars by default | Static HTML table that sizes to the available width (needs ~351px). `take_screenshots.py` now shows real scrollbars and adds `06_pnl_900px.png` at a real 900x1000 viewport, failing if the table does not fit |
| 10 | Used `ActiveDirectoryInteractive` (browser sign-in) for the Azure SQL loader and the dbt `azure` target | Sign-in failed with `Failed to authenticate the user '' in Entra ID ... Error code 0x534; state 11`, first with a personal Microsoft account, then with a work account, so the account was not the cause. On Windows, `mssql_python` does not run Interactive auth itself: it hands it to the native ODBC driver (`mssql_python/auth.py`: "On Windows, Interactive auth is handled natively by the ODBC driver"), and that handler fails on this machine | Tried `ActiveDirectoryDeviceCode` next (run in Python by `azure-identity` on every OS). The tenant's security defaults block device-code sign-in (Entra sign-in log error 530035); security defaults were kept on rather than weakened to make the tool work. Final approach: Azure CLI (ZIP package in `D:\Tools\AzureCLI`, cache in `AZURE_CONFIG_DIR=D:\Tools\azure-config`, so nothing lands on the full C: drive), `az login --tenant ... --allow-no-subscriptions`, and `Authentication=ActiveDirectoryDefault` in both the loader and the dbt `azure` target, so `DefaultAzureCredential` uses the CLI login. No user name or password in the connection or the repo |
| 11 | Wrote `scripts/compare_targets.py` to report keys present on only one target | The "missing on ..." message named the wrong side (the condition was inverted). The real run had no missing keys, so it only showed up when the comparison was fed deliberately different data | Fixed the condition; checked with a 0.02 difference (flagged), a 0.01 difference (not flagged, equal to the tolerance) and a key missing on each side (each reported on the correct side) |
| 12 | Gave the finance-only RLS predicate `security.fn_finance_only` a `sql_variant` parameter (bound to the table's first column, whose value is not used) | `dbt build --target azure` failed on `dim_employee`: `Operand type clash: varchar(max) is incompatible with sql_variant`. `varchar(max)` columns cannot convert to `sql_variant` | Parameter changed to `nvarchar(max)`, which every column type in the marts converts to implicitly. The failed post-hook rolled back the whole model, so the existing table stayed in place |
| 13 | Made `security/azure_security.sql` re-runnable by saving each RLS policy's `predicate_definition` from `sys.security_predicates`, dropping the policies, replacing the functions and recreating the policies from the saved text | The re-run failed with `Incorrect syntax near '('`: SQL Server stores the definition wrapped in parentheses, and `ADD FILTER PREDICATE` does not accept them. The script's single transaction rolled back, so the existing policies were kept | Strip the outer parentheses when recreating. The re-run then preserved every policy while replacing the functions |
| 14 | Opened Azure connections for dashboard users with `EXECUTE AS USER = 'dashboard_app' WITH NO REVERT` plus read-only session context, then closed them normally | Every `close()` failed with "Connection may have been terminated by the server". mssql_python turns on connection pooling automatically; `close()` returned the connection to the pool, whose reset cannot undo `WITH NO REVERT`, so the server ended the session. Failing was the safe outcome: a successful reset and reuse would have handed one user's identity and context to the next | `dashboard/azure_warehouse.py` calls `mssql_python.pooling(enabled=False)`, so `close()` really closes |
| 15 | Ran the dashboard against Azure with its existing unqualified SQL (`FROM rpt_pnl_lines`) | `Invalid object name 'rpt_pnl_lines'` for every user: DuckDB resolves unqualified names to `main`, but `dashboard_app`'s default schema on Azure was `dbo` | `ALTER USER dashboard_app WITH DEFAULT_SCHEMA = analytics` in the security script, so the same SQL text runs on both backends |
| 16 | Used gitleaks' own pre-commit hook `gitleaks-system` as published | It blocked EVERY commit, clean or not, with a usage error: the upstream hook does not set `pass_filenames: false`, so pre-commit appended the staged file names, and `gitleaks git` accepts at most one path. Found by testing in a throwaway repo that a clean commit also passes, not only that a secret is blocked | `pass_filenames: false` in `.pre-commit-config.yaml` (gitleaks scans the staged changes itself with `--staged`). Retested: a fake GitHub token is blocked (`github-pat`), a clean commit passes |
| 17 | Checked the CI identity's database permissions with a dry run before the first nightly run: impersonated `id-southbank-ci` and ran each operation the pipeline performs (truncate/insert, create/rename/drop tables and views, drop/create RLS policies, impersonation), rolled back | The first real run failed on every table model and the snapshot: `The SELECT permission was denied on the object 'sql_expression_dependencies' ... schema 'sys'`. dbt-sqlserver reads that catalog view when it rebuilds a table (to find dependent views), and it needs VIEW DEFINITION plus SELECT on the view, which only db_owner has by default. The dry run tested the DDL the pipeline issues, not the adapter's own metadata queries, and every local build had run as db_owner | `GRANT VIEW DEFINITION` (metadata only, no table data) and `GRANT SELECT ON sys.sql_expression_dependencies` to `southbank_etl` in `security/azure_security.sql`. Proved by impersonating `id-southbank-ci` and running `SELECT TOP 1 * FROM sys.sql_expression_dependencies`. The real test of a CI identity is a real CI run; the nightly workflow is now that test |

## Lesson 1 - data profiling findings

Found by running `scripts/Explore.py` against the raw exports.

- **Shopify order lines:** 97 lines are identical duplicates. Dedupe on `line_id`.
- **Timestamps are UTC.** Melbourne is UTC+11 (daylight saving) / UTC+10.
- **Prices are GST-inclusive.**
- **Stripe amounts are in cents.**
- **Amazon settlement:** dates are `DD.MM.YYYY`. Fees are negative amounts. 43 refunds.
- **Deputy timesheets:** only `APPROVED` timesheets are paid. 21 are `REJECTED`; 7 are `PENDING`, all on 29–30 June.
- **Employees:** `employees.csv` has one location per employee, so E007's location history is missing.
- **Payroll:** weekend penalty rates are 1.25x (Saturday) and 1.5x (Sunday). Super is 12% of all wages.

## Lesson 2 - testing the macros

- **Macro checks write `case when <macro result> = <expected> then 0 else 1 end`, not `<>`.**
  If a macro returns `NULL`, `NULL <> expected` is also `NULL`, so a `<>` check
  would not flag it and the test would pass. With `= ... then 0 else 1`, a `NULL`
  result goes to `else 1` and is counted as a failure.

## Lesson 6 - dashboard review

- **The dashboard is now checked at 390px (phone), 900px (laptop with sidebar open) and
  1400px (desktop).** The review that found corrections 4–6 was at ~900px, a width the
  first version had not been checked at.
- **Screenshots come from `scripts/take_screenshots.py`** (Playwright). The script fails if
  Streamlit shows an exception, and if the `ops.melbourne` page mentions "Brisbane" or
  "Amazon", so the location filter is checked every time the screenshots are refreshed.

## Lesson 7 - the same dbt project on Azure SQL Database

- **Loading:** `scripts/load_to_azure.py` loads every CSV into `raw.<file name>` as
  `NVARCHAR(400)` (empty fields as `NULL`, as DuckDB's `read_csv(all_varchar=true)` reads
  them), so the staging models cast the same text on both targets. Both sources have
  `schema: raw`; DuckDB keeps reading the CSVs through `external_location`.
- **First `dbt build --target azure`: 137 passed, 2 errors, 17 skipped.** The staging and
  intermediate models and the dispatch macros needed no changes. The T-SQL fixes, one at
  a time:
  1. **`dim_date`** - `The ORDER BY clause is invalid in views, inline functions, derived
     tables, subqueries, and common table expressions...`. dbt's generic `dbt.date_spine`
     (not overridden by dbt-sqlserver) compiles to `ORDER BY` inside a CTE, a `WITH` nested
     inside a CTE and `row_number() over (order by 1)`; DuckDB accepts all three, T-SQL none.
     Fix: days generated in the model from a 0-9 digits CTE cross-joined three times, turned
     into dates with dbt's cross-database `dbt.dateadd` and limited with `dbt.datediff`.
     Same output on both targets: 181 days, 1 Jan - 30 Jun 2026.
  2. **`assert_macros_work`** - `Incorrect syntax near '<U+FEFF>'` (U+FEFF is an invisible character, shown here by name). The
     file started with a UTF-8 byte-order mark, probably from being saved by PowerShell 5.1.
     DuckDB tolerated it; dbt-sqlserver wraps test SQL in its own query, so the BOM landed
     mid-statement. Fix: saved the file as UTF-8 without BOM; no other byte changed. It was
     the only project file with a BOM. With this test passing, the `sqlserver__` macros
     are now checked on Azure SQL (see correction 3).
- **After the fixes: 156/156 on Azure SQL and 156/156 on DuckDB**, including
  `assert_xero_reconciles` and `assert_payroll_reconciles` on both. No test was weakened
  or removed.
- **`scripts/compare_targets.py`** runs the same queries on both targets: P&L by month x
  location (revenue, COGS, channel fees, labour, contribution), row counts of all 11 marts
  and reconciliation status counts. It exits 1 on any difference above 0.01 or any row
  present on only one side. Result: 18 + 11 + 3 rows, no differences.
- **Firewall:** this connection leaves through more than one public IP (two seen so
  far), so each needed its own Azure SQL firewall rule. A third will need another rule.
