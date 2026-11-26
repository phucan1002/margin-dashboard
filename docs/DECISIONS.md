# Decisions

Corrections made to AI-agent output during the build, and why.

| # | What the agent did | What was wrong | What I changed |
|---|---|---|---|
| 1 | Read the Amazon settlement CSV with DuckDB's automatic format detection | DuckDB silently auto-detected the `DD.MM.YYYY` format of `posted-date`. Nothing in the output says which format it chose, so a wrong guess (e.g. day and month swapped) would go unnoticed | Read CSVs as text and parse dates with an explicit format |
| 2 | Summed money columns as `DOUBLE` | Floating-point error: a total came out as `81579.77999999827` | Use `DECIMAL` for money |
| 3 | Tested the macros by running `dbt show --inline` from PowerShell 5.1 | PowerShell 5.1 strips double quotes from arguments passed to programs like `dbt`, so the query dbt ran was not the one written. Found by reading the compiled SQL in the error message | Move the macro checks into a dbt test, `assert_macros_work`, which will also test the Azure SQL macros in Lesson 7 |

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
