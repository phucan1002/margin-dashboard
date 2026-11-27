-- Grain: one row per amount line in the Amazon settlement report:
--   order × sku × transaction type (Order/Refund) × amount description (Principal, Commission, ...).
-- Source rows are all text (all_varchar); every column is cast explicitly here.
-- Amounts keep Amazon's signs (fees negative). Sign handling is an intermediate-layer rule.
-- Source column names contain hyphens, so they are quoted ("..." works in DuckDB and T-SQL).

with source as (

    select * from {{ source('raw', 'amazon_settlement') }}

),

typed as (

    select
        cast("settlement-id"      as {{ dbt.type_string() }}) as settlement_id,
        {{ parse_ddmmyyyy('"posted-date"') }}                   as posted_date,
        cast("order-id"           as {{ dbt.type_string() }}) as order_id,
        cast(sku                  as {{ dbt.type_string() }}) as sku,
        cast("quantity-purchased" as integer)                  as quantity_purchased,
        cast("transaction-type"   as {{ dbt.type_string() }}) as transaction_type,
        cast("amount-type"        as {{ dbt.type_string() }}) as amount_type,
        cast("amount-description" as {{ dbt.type_string() }}) as amount_description,
        cast(amount               as decimal(12, 2))           as amount
    from source

)

select
    -- No key column in the export; build one from the columns that define the grain.
    concat(order_id, '|', sku, '|', transaction_type, '|', amount_description) as settlement_line_id,
    settlement_id,
    posted_date,
    order_id,
    sku,
    quantity_purchased,
    transaction_type,
    amount_type,
    amount_description,
    amount
from typed
