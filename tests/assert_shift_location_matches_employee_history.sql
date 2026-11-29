-- Every approved shift must be worked at the location dim_employee says the employee was
-- based at on that date. A mismatch means either the HR location history is wrong or
-- incomplete, or the timesheet location is wrong.
-- LEFT JOIN: a shift with no valid employee version (NULL employee_sk) also fails.
-- Returns one row per failing shift; passes when no rows come back.

select
    f.timesheet_id,
    f.employee_id,
    f.shift_date,
    f.location   as timesheet_location,
    d.location   as employee_location
from {{ ref('fct_labour_shifts') }} f
left join {{ ref('dim_employee') }} d
    on d.employee_sk = f.employee_sk
where d.employee_sk is null
   or not (d.location = f.location)
