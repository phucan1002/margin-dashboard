-- Grain: one row per Shopify order line (line_id).
-- Source rows are all text (all_varchar); every column is cast explicitly here.

with source as (

    select * from {{ source('raw', 'shopify_order_lines') }}

),

-- The export contains exact duplicate rows (same line_id, all columns identical).
-- Keep one row per line_id. ROW_NUMBER in a subquery instead of QUALIFY (not in T-SQL).
deduplicated as (

    select *
    from (
        select
            source.*,
            row_number() over (
                partition by line_id
                order by created_at
            ) as row_num
        from source
    ) numbered
    where row_num = 1

),

typed as (

    select
        cast(order_id          as {{ dbt.type_string() }}) as order_id,
        cast(line_id           as {{ dbt.type_string() }}) as line_id,
        cast(created_at        as {{ dbt.type_string() }}) as created_at_utc,
        {{ to_melbourne_date('created_at') }}               as order_date,
        cast(shipping_province as {{ dbt.type_string() }}) as shipping_province,
        cast(sku               as {{ dbt.type_string() }}) as sku,
        cast(quantity          as integer)                  as quantity,
        cast(unit_price        as decimal(10, 2))           as unit_price,
        cast(line_discount     as decimal(10, 2))           as line_discount,
        cast(currency          as {{ dbt.type_string() }}) as currency
    from deduplicated

)

select
    order_id,
    line_id,
    created_at_utc,
    order_date,
    shipping_province,
    sku,
    quantity,
    unit_price,
    line_discount,
    cast(unit_price * quantity - line_discount as decimal(10, 2)) as net_sales_inc_gst,
    -- Derived money is NOT rounded per line (DECIMAL(18,6)): Xero sums unrounded line
    -- values and rounds only the monthly total. Round to 2 dp in reporting models only.
    cast(
        (unit_price * quantity - line_discount)
        / (1 + cast({{ var('gst_rate') }} as decimal(5, 4)))
        as decimal(18, 6)
    )                                                              as net_sales_ex_gst,
    currency
from typed
