-- Grain: one row per calendar day, 2026-01-01 to 2026-06-30 (the reporting period).
--
-- Days are generated with plain portable SQL rather than dbt.date_spine: dbt's generic
-- date_spine compiles to ORDER BY inside a CTE and a WITH nested inside a CTE, which
-- DuckDB accepts but T-SQL (Azure SQL) rejects, and dbt-sqlserver does not override it.
-- digits x digits x digits gives day offsets 0-999; offsets before the (exclusive) end
-- date become days via dbt's cross-database dateadd/datediff.

{% set start_date = "cast('2026-01-01' as date)" %}
{% set end_date_exclusive = "cast('2026-07-01' as date)" %}

with digits as (

    select 0 as d union all select 1 union all select 2 union all select 3
    union all select 4 union all select 5 union all select 6 union all select 7
    union all select 8 union all select 9

),

day_offsets as (

    select units.d + 10 * tens.d + 100 * hundreds.d as day_offset
    from digits as units
    cross join digits as tens
    cross join digits as hundreds

),

typed as (

    select cast({{ dbt.dateadd('day', 'day_offset', start_date) }} as date) as date_day
    from day_offsets
    where day_offset < {{ dbt.datediff(start_date, end_date_exclusive, 'day') }}

)

select
    date_day,
    {{ month_key('date_day') }}                                   as month_key,
    {{ iso_day_of_week('date_day') }}                             as iso_day_of_week,
    cast(case when {{ iso_day_of_week('date_day') }} in (6, 7)
              then 1 else 0 end as {{ dbt.type_boolean() }})      as is_weekend
from typed
