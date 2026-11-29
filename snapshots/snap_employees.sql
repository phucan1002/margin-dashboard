{#
  Records changes to each employee's current_location and hourly_rate from the first run
  onwards. Each run compares the export with the last snapshot; when either column has
  changed, the old row is closed (dbt_valid_to) and a new row opened (dbt_valid_from).
  dbt_valid_from is the time dbt NOTICED the change, not the date it took effect.

  Only the tracked columns are selected: full_name is deliberately left out so personal
  names are not copied outside staging.
#}
{% snapshot snap_employees %}

{{
    config(
        unique_key='employee_id',
        strategy='check',
        check_cols=['current_location', 'hourly_rate'],
    )
}}

select
    employee_id,
    current_location,
    hourly_rate
from {{ ref('stg_employees') }}

{% endsnapshot %}
