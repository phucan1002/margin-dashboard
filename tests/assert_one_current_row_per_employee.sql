-- Every employee in the employees export must have exactly one current row in dim_employee.
-- Starts from stg_employees (LEFT JOIN) so an employee missing from the dimension is
-- counted as 0 current rows and fails, instead of being silently absent.
-- Uses count(case when ... = 1 ...): a NULL is_current is not counted, so it also fails.
-- Returns one row per failing employee; the test passes when no rows come back.

select
    e.employee_id,
    count(case when d.is_current = 1 then 1 end) as current_rows
from {{ ref('stg_employees') }} e
left join {{ ref('dim_employee') }} d
    on d.employee_id = e.employee_id
group by e.employee_id
having count(case when d.is_current = 1 then 1 end) <> 1
