-- Grain: one row per Deputy timesheet (timesheet_id). ALL statuses are kept
-- (APPROVED / PENDING / REJECTED); which ones count as paid is decided downstream.
-- Times are text 'YYYY-MM-DD HH:MM' with no zone (local shift times as exported).

with source as (

    select * from {{ source('raw', 'deputy_timesheets') }}

),

typed as (

    select
        cast(timesheet_id  as {{ dbt.type_string() }})    as timesheet_id,
        cast(employee_id   as {{ dbt.type_string() }})    as employee_id,
        cast(location      as {{ dbt.type_string() }})    as location,
        cast(shift_date    as date)                        as shift_date,
        -- dbt.type_timestamp() = TIMESTAMP in DuckDB, datetime2 in T-SQL
        -- (T-SQL's own "timestamp" type is a row version, not a date-time).
        cast(start_time    as {{ dbt.type_timestamp() }}) as start_time,
        cast(end_time      as {{ dbt.type_timestamp() }}) as end_time,
        cast(break_minutes as integer)                     as break_minutes,
        cast(status        as {{ dbt.type_string() }})    as status
    from source

)

select
    timesheet_id,
    employee_id,
    location,
    shift_date,
    start_time,
    end_time,
    break_minutes,
    {{ dbt.datediff('start_time', 'end_time', 'minute') }} - break_minutes as paid_minutes,
    status
from typed
