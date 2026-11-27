-- Grain: one row per employee (employee_id).
-- home_location is the employee's location at the time of export only; the file holds no
-- history, so it is renamed current_location to stop it being used for past periods.

with source as (

    select * from {{ source('raw', 'employees') }}

)

select
    cast(employee_id   as {{ dbt.type_string() }}) as employee_id,
    cast(full_name     as {{ dbt.type_string() }}) as full_name,
    cast(home_location as {{ dbt.type_string() }}) as current_location,
    cast(hourly_rate   as decimal(10, 2))           as hourly_rate
from source
