-- Every month × location × account line must reconcile to the Xero P&L (CLAUDE.md):
-- either Matched, or Explained by an approved row in seeds/reconciliation_exceptions.csv.
-- Returns the lines that are neither; passes when no rows come back.
-- "case when status in (...) then 0 else 1" so a NULL status also fails.

select *
from {{ ref('rpt_reconciliation_xero') }}
where case when status in ('Matched', 'Explained') then 0 else 1 end = 1
