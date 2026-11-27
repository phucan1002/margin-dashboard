-- Grain: one row per Stripe balance transaction (transaction_id).
-- Source rows are all text (all_varchar); every column is cast explicitly here.
-- Stripe exports amounts as integer cents; converted to dollars here. Signs kept as exported.

with source as (

    select * from {{ source('raw', 'stripe_balance_transactions') }}

),

typed as (

    select
        cast(id   as {{ dbt.type_string() }})                        as transaction_id,
        cast(type as {{ dbt.type_string() }})                        as transaction_type,
        -- Payout rows have no order; treat blank or whitespace-only as NULL.
        cast(nullif(trim(order_id), '') as {{ dbt.type_string() }}) as order_id,
        cast(cast(amount as bigint) / 100.0 as decimal(12, 2))       as amount,
        cast(cast(fee    as bigint) / 100.0 as decimal(12, 2))       as fee,
        cast(cast(net    as bigint) / 100.0 as decimal(12, 2))       as net,
        {{ from_unix_seconds('created') }}                           as created_at_utc,
        cast(currency as {{ dbt.type_string() }})                    as currency
    from source

)

select
    transaction_id,
    transaction_type,
    order_id,
    amount,
    fee,
    net,
    created_at_utc,
    {{ utc_timestamp_to_melbourne_date('created_at_utc') }} as transaction_date,
    currency
from typed
