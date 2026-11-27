-- Grain: one row per Shopify refund (refund_id). Each refund points at one order line.
-- Source rows are all text (all_varchar); every column is cast explicitly here.
-- Refund amounts are kept as exported (positive, GST-inclusive).

with source as (

    select * from {{ source('raw', 'shopify_refunds') }}

),

typed as (

    select
        cast(refund_id    as {{ dbt.type_string() }}) as refund_id,
        cast(order_id     as {{ dbt.type_string() }}) as order_id,
        cast(line_id      as {{ dbt.type_string() }}) as line_id,
        cast(processed_at as {{ dbt.type_string() }}) as processed_at_utc,
        {{ to_melbourne_date('processed_at') }}         as refund_date,
        cast(quantity     as integer)                  as quantity,
        cast(amount       as decimal(10, 2))           as refund_inc_gst
    from source

)

select
    refund_id,
    order_id,
    line_id,
    processed_at_utc,
    refund_date,
    quantity,
    refund_inc_gst,
    -- Derived money: DECIMAL(18,6), not rounded per line (see CLAUDE.md data rules).
    cast(
        refund_inc_gst / (1 + cast({{ var('gst_rate') }} as decimal(5, 4)))
        as decimal(18, 6)
    ) as refund_ex_gst
from typed
