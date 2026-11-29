-- Grain: one row per Xero account used in the margin calculation (seed chart_of_accounts).

select
    cast(account_code  as {{ dbt.type_string() }}) as account_code,
    cast(account_name  as {{ dbt.type_string() }}) as account_name,
    cast(account_class as {{ dbt.type_string() }}) as account_class
from {{ ref('chart_of_accounts') }}
