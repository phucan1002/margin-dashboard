-- Grain: one row per approved (paid) Deputy shift. Unrounded.
-- location is where the shift was worked (from the timesheet).

with shifts as (

    select * from {{ ref('int_labour_cost_by_shift') }}

),

dim_employee as (

    select * from {{ ref('dim_employee') }}

)

select
    s.timesheet_id,
    -- Rule: join the employee version valid ON THE SHIFT DATE (SCD Type 2 "as of" join).
    -- valid_from/valid_to are inclusive; the current row has valid_to NULL.
    -- LEFT JOIN so a shift with no valid version keeps a NULL key and fails not_null.
    d.employee_sk,                                   -- FK dim_employee.employee_sk
    s.employee_id,
    s.shift_date,                                    -- FK dim_date.date_day
    s.location,                                      -- FK dim_location.location
    -- Rule: wages post to 477 Wages - Warehouse, super to 478 Superannuation.
    cast('477' as {{ dbt.type_string() }}) as wage_account_code,   -- FK dim_account
    cast('478' as {{ dbt.type_string() }}) as super_account_code,  -- FK dim_account
    s.earnings_type,
    s.multiplier,
    s.paid_minutes,
    s.paid_hours,
    s.hourly_rate,
    s.wage_cost,
    s.super_cost
from shifts s
left join dim_employee d
    on  d.employee_id = s.employee_id
    and s.shift_date >= d.valid_from
    and (d.valid_to is null or s.shift_date <= d.valid_to)
