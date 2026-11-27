-- Grain: one row per month × location × account - the grain we reconcile to.
-- Source of truth for reconciliation. Amounts kept exactly as in Xero (signs unchanged).

with source as (

    select * from {{ source('client_records', 'xero_profit_and_loss') }}

),

typed as (

    select
        -- 'YYYY-MM' text, same shape as the month_key macro output, so they join directly.
        cast(month             as {{ dbt.type_string() }}) as month,
        cast(tracking_location as {{ dbt.type_string() }}) as location,
        -- Account codes are identifiers, not numbers: kept as text.
        cast(account_code      as {{ dbt.type_string() }}) as account_code,
        cast(account_name      as {{ dbt.type_string() }}) as account_name,
        cast(account_type      as {{ dbt.type_string() }}) as account_type,
        cast(amount            as decimal(12, 2))           as amount
    from source

)

select
    -- No key column in the export; build one from the columns that define the grain.
    concat(month, '|', location, '|', account_code) as xero_line_id,
    month,
    location,
    account_code,
    account_name,
    account_type,
    amount
from typed
