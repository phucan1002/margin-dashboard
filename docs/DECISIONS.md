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
