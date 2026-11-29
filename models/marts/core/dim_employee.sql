-- Grain: one row per employee per period at a location (SCD Type 2).
-- Location history comes from HR (seed employee_location_history), because the
-- employees export only holds the current location. full_name is deliberately NOT
-- selected: personal names stay in staging and never reach a mart.

with history as (

    select * from {{ ref('employee_location_history') }}

),

employees as (

    select * from {{ ref('stg_employees') }}

)

select
    -- Surrogate key: one value per employee version. employee_id + valid_from is unique
    -- because an employee cannot start two location periods on the same day.
    concat(h.employee_id, '|', cast(h.valid_from as {{ dbt.type_string() }})) as employee_sk,
    cast(h.employee_id as {{ dbt.type_string() }})                            as employee_id,
    cast(h.location as {{ dbt.type_string() }})                               as location,
    -- valid_from / valid_to are inclusive dates. The current row has valid_to NULL.
    h.valid_from,
    h.valid_to,
    cast(case when h.valid_to is null then 1 else 0 end as {{ dbt.type_boolean() }}) as is_current,
    -- Rule: hourly_rate is the CURRENT rate from the employees export, repeated on every
    -- version. The export has no rate history; snap_employees captures changes from now on.
    e.hourly_rate
from history h
left join employees e
    on e.employee_id = h.employee_id
