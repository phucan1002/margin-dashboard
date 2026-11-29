-- Timesheet-based labour cost must agree with payroll per employee per pay run
-- (within payroll_tolerance). Returns the rows that do not; passes when none come back.

select *
from {{ ref('rpt_reconciliation_payroll') }}
where case when status = 'Matched' then 0 else 1 end = 1
