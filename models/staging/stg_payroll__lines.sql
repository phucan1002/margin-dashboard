-- Grain: one row per pay run × employee × earnings type (ORDINARY, SATURDAY, SUNDAY, SUPER).
-- SUPER lines have no hours or rate in the export; blanks become NULL.

with source as (

    select * from {{ source('raw', 'payroll_lines') }}

),

typed as (

    select
        cast(pay_run_id    as {{ dbt.type_string() }})       as pay_run_id,
        cast(period_start  as date)                           as period_start,
        cast(period_end    as date)                           as period_end,
        cast(pay_date      as date)                           as pay_date,
        cast(employee_id   as {{ dbt.type_string() }})       as employee_id,
        cast(earnings_type as {{ dbt.type_string() }})       as earnings_type,
        cast(nullif(trim(hours), '') as decimal(10, 2))       as hours,
        -- rate is exported with 4 decimals (e.g. 40.6250 = 1.25 x 32.50)
        cast(nullif(trim(rate), '')  as decimal(10, 4))       as rate,
        cast(amount        as decimal(12, 2))                 as amount
    from source

)

select
    -- No key column in the export; build one from the columns that define the grain.
    concat(pay_run_id, '|', employee_id, '|', earnings_type) as payroll_line_id,
    pay_run_id,
    period_start,
    period_end,
    pay_date,
    employee_id,
    earnings_type,
    hours,
    rate,
    amount
from typed
