# Reconciliation issues

Differences between our dbt models and the client's Xero P&L
(`data/client_records/xero_profit_and_loss.csv`) that are **not** fixed in the models.
Each one needs a decision before the affected figures are released.

Found 2026-11-27 by comparing `int_sales_events`, `int_channel_fees` and
`int_labour_cost_by_shift` with Xero at month × location × account.
Accounts 200/201 (revenue) and 310 (COGS) match exactly in every month and location.

## 1. March 2026: 1,850.00 of fees in a different account/location (explained)

| Account | Location | Month | Xero | Our model | Difference |
|---|---|---|---:|---:|---:|
| 404 Merchant Fees | Melbourne | 2026-03 | 2,681.13 | 831.13 | −1,850.00 |
| 405 Amazon Selling Fees | Amazon FBA | 2026-03 | 2,380.63 | 4,230.63 | +1,850.00 |

Evidence that this looks like a coding error in Xero rather than in our models:

- The two differences are exactly equal and opposite in the same month; total fees match.
- 1,850.00 is a round number. No single source line is close to it: the largest Stripe fee
  is 8.35 and the largest Amazon fee line is 47.23.
- Xero's Melbourne 404 in March (2,681.13) is about 3x every other month (711.96–873.20).
  Xero's Amazon 405 in March (2,380.63) is far below every other month (3,685.95–4,408.68).
- All other 404/405 month × location rows match to the cent, including Feb and Apr, so it
  is not a timing difference. No Amazon settlement totals 1,850.00 either.

Possible explanation (unconfirmed): a manual journal of 1,850.00 of Amazon fees posted to
404 Merchant Fees with tracking Melbourne instead of 405 / Amazon FBA.

**Status:** explained, 2026-11-29. Confirmed as a miscoding in the client's Xero, not a
model error: Amazon settlement fees for March = 4,230.63 and Stripe Melbourne fees for March
= 831.13, both equal to the dashboard. The models are not adjusted. Both lines are recorded
in `seeds/reconciliation_exceptions.csv` and show as `Explained` in
`rpt_reconciliation_xero`.

## 2. Feb 2026 Melbourne super: 0.01 rounding difference (decided)

| Account | Location | Month | Xero | Exact (unrounded) | Our model rounded |
|---|---|---|---:|---:|---:|
| 478 Superannuation | Melbourne | 2026-02 | 2,243.44 | 2,243.445000 | 2,243.45 |

- The exact sum of super for the month is exactly half a cent: 2,243.445000.
- `ROUND` in DuckDB and T-SQL rounds a half up (away from zero), giving 2,243.45.
  Xero shows 2,243.44, which is what round-half-to-even ("banker's rounding") gives.
- The other ties in the data agree with half-to-even too: Brisbane Feb wages 11,578.975 →
  11,578.98 and Melbourne Feb wages 18,695.375 → 18,695.38. Both methods give the same
  result for those, so this super row is the only one that distinguishes them.

**Status:** decided by Phúc Ân, 2026-12-01. Keep `ROUND` half-up in the reporting models.
The 0.01 difference is accepted within `reconciliation_tolerance` (1.00 per month × location
× account line, `dbt_project.yml`), so the line shows as `Matched`. It changes no
whole-dollar figure in the dashboard or the README.
