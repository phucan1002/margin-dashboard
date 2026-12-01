# 10-minute walkthrough – script outline

Prompts, not lines to read. Say it in your own words.

## Before recording

```powershell
.\.venv\Scripts\Activate.ps1
$env:DBT_PROFILES_DIR = "."
dbt build                        # fresh warehouse, 156/156
dbt docs generate                # lineage graph for 3:00
az login --tenant $env:AZURE_TENANT_ID --allow-no-subscriptions   # for 7:00
```

Open in tabs: dashboard (`streamlit run dashboard/app.py`), `dbt docs serve --port 8081`,
GitHub Actions run 46456846419, the editor zoomed to 150%. Check `git status` is clean.

## Script

| Time | Show | Say (key points) |
|---|---|---|
| **0:00 – 1:00** Problem | README top | Southbank Homewares sells on Shopify and Amazon AU from three fulfilment locations: Melbourne, Brisbane, Amazon FBA. One question: margin by location after COGS, channel fees and labour. Eight raw exports, with the client's Xero P&L as the source of truth. All data is synthetic. |
| **1:00 – 3:00** Dashboard | Dashboard as `founder`, then switch to `ops.melbourne` | Jan–Jun 2026: revenue $522,970, contribution $66,071. Melbourne is −$17,929 (−8.9%); labour is 66% of its revenue. Brisbane +$52,415. Amazon FBA has no warehouse labour. Switch to the Melbourne manager: only Melbourne data reaches the page and the Reconciliation and Data quality tabs are gone. The filtering happens in SQL, not by hiding things on screen. |
| **3:00 – 4:00** Architecture + lineage | dbt docs lineage graph (`rpt_pnl_lines` upstream) | Staging: one model per source, explicit casts, Melbourne dates, duplicates removed. Intermediate: business rules (sales events, channel fees, labour cost per shift). Marts: star schema, then `rpt_pnl_lines` at Xero's grain (month × location × account). The same project builds on DuckDB locally and Azure SQL in production. |
| **4:00 – 6:00** The $1,850 investigation | `docs/reconciliation_issues.md` #1, then Reconciliation tab | In March, Melbourne 404 Merchant Fees is $1,850 higher in Xero and Amazon 405 is $1,850 lower. The evidence: equal and opposite; a round number when the largest source fee lines are $8.35 and $47.23; Melbourne 404 is about 3x every other month; Feb and Apr match to the cent. Amazon settlement fees for March are $4,230.63 and Stripe Melbourne fees are $831.13, both the same as the dashboard. So it's a miscoding in the client's Xero. I didn't change the model; it's recorded as an approved exception with a reason and an approver, and the lines show as `Explained`. |
| **6:00 – 7:00** Break the release gate live | Editor: `seeds/reconciliation_exceptions.csv`; terminal | Delete the `2026-03,Melbourne,404` line, save, run `dbt build`. It stops at **`FAIL 1 assert_xero_reconciles`** and the line's status is `INVESTIGATE`. Restore it with `git checkout -- seeds/reconciliation_exceptions.csv`, run `dbt build` again, and it's 156/156. A wrong number can't be released without someone approving the difference. |
| **7:00 – 8:30** Azure + security | Terminal: `python scripts/check_security.py`; GitHub run 46456846419 | Row-level security on every mart: a Melbourne session sees only Melbourne, pay data is finance-only, no session context means no rows; masking on employee names and rates. The script runs 47 checks, all passing. Nightly GitHub Actions: signs in to Azure with OIDC as a managed identity (no stored secret), opens a firewall rule for the runner, loads, builds 156/156, compares with DuckDB (no differences), runs the security checks and always removes the firewall rule. |
| **8:30 – 9:30** Corrections to the agent's work | `docs/DECISIONS.md` | Pick two or three. **#2:** money summed as `DOUBLE` gave `81579.77999999827`, so I switched to `DECIMAL`. **#9:** the agent "fitted" the P&L table at 900px, but it was still clipped in a real window; the screenshot check missed it twice because the test window was too tall and Playwright hides scrollbars. **#17:** the CI permissions dry run tested the DDL, not dbt's own metadata queries, so the first real run failed. The real test of a CI identity is a real CI run. |
| **9:30 – 10:00** What I'd do differently | `docs/reconciliation_issues.md` #2 | Agree conventions such as rounding with the client before building: a 0.01 super difference had to be decided after the fact. Test as the real CI identity from the start. Thank you. |

## If something goes wrong on camera

Say what you would check next and why. Debugging out loud is part of the job.
