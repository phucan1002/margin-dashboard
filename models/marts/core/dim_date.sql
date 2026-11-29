-- Grain: one row per calendar day, 2026-01-01 to 2026-06-30 (the reporting period).
-- dbt.date_spine is dbt's cross-database day generator; its end date is EXCLUSIVE,
-- hence 2026-07-01.

with days as (

    {{ dbt.date_spine(
        datepart='day',
        start_date="cast('2026-01-01' as date)",
        end_date="cast('2026-07-01' as date)"
    ) }}

),

typed as (

    select cast(date_day as date) as date_day
    from days

)

select
    date_day,
    {{ month_key('date_day') }}                                   as month_key,
    {{ iso_day_of_week('date_day') }}                             as iso_day_of_week,
    cast(case when {{ iso_day_of_week('date_day') }} in (6, 7)
              then 1 else 0 end as {{ dbt.type_boolean() }})      as is_weekend
from typed
