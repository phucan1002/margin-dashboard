-- Grain: one row per revenue event (a Shopify sale line, a Shopify refund, or an Amazon
-- Principal line), both channels, all money ex GST and unrounded (DECIMAL(18,6)).
-- Every branch casts every column so UNION ALL lines up identically on DuckDB and T-SQL.

with order_lines as (

    select * from {{ ref('stg_shopify__order_lines') }}

),

refunds as (

    select * from {{ ref('stg_shopify__refunds') }}

),

amazon as (

    select * from {{ ref('stg_amazon__settlement') }}

),

products as (

    select * from {{ ref('stg_products') }}

),

state_location as (

    select * from {{ ref('state_fulfilment_location') }}

),

shopify_sales as (

    select
        ol.order_date                                              as event_date,
        cast('Shopify' as {{ dbt.type_string() }})                 as channel,
        -- Rule: a Shopify order is fulfilled by the warehouse for its shipping state
        -- (seed state_fulfilment_location). LEFT JOIN so an unmapped state shows up as a
        -- NULL location and fails the not_null test instead of silently dropping revenue.
        cast(sl.location as {{ dbt.type_string() }})               as location,
        cast('sale' as {{ dbt.type_string() }})                    as event_type,
        cast(ol.line_id as {{ dbt.type_string() }})                as source_ref,
        cast(ol.sku as {{ dbt.type_string() }})                    as sku,
        cast(ol.quantity as integer)                               as quantity,
        cast(ol.net_sales_ex_gst as decimal(18, 6))                as revenue_ex_gst,
        -- Rule: COGS = quantity x current unit cost (ex GST) from products.
        cast(ol.quantity * p.unit_cost_ex_gst as decimal(18, 6))   as cogs
    from order_lines ol
    left join state_location sl
        on sl.shipping_province = ol.shipping_province
    left join products p
        on p.sku = ol.sku

),

shopify_refunds as (

    select
        -- Rule: a refund is recognised on the date it was processed (refund_date).
        r.refund_date                                              as event_date,
        cast('Shopify' as {{ dbt.type_string() }})                 as channel,
        -- Rule: a refund belongs to the location that fulfilled the original sale line.
        cast(sl.location as {{ dbt.type_string() }})               as location,
        cast('refund' as {{ dbt.type_string() }})                  as event_type,
        cast(r.refund_id as {{ dbt.type_string() }})               as source_ref,
        cast(ol.sku as {{ dbt.type_string() }})                    as sku,
        -- Rule: refunds reduce revenue and quantity, so both are negative.
        cast(-r.quantity as integer)                               as quantity,
        cast(-r.refund_ex_gst as decimal(18, 6))                   as revenue_ex_gst,
        -- Rule (client): refunded stock is written off, so COGS is not reversed.
        cast(0 as decimal(18, 6))                                  as cogs
    from refunds r
    left join order_lines ol
        on ol.line_id = r.line_id
    left join state_location sl
        on sl.shipping_province = ol.shipping_province

),

amazon_principal as (

    select
        -- Rule: Amazon revenue is recognised on the settlement posted date.
        a.posted_date                                              as event_date,
        cast('Amazon' as {{ dbt.type_string() }})                  as channel,
        -- Rule: all Amazon orders are fulfilled by Amazon FBA.
        cast('Amazon FBA' as {{ dbt.type_string() }})              as location,
        cast(case a.transaction_type
                 when 'Order'  then 'sale'
                 when 'Refund' then 'refund'
             end as {{ dbt.type_string() }})                       as event_type,
        cast(a.settlement_line_id as {{ dbt.type_string() }})      as source_ref,
        cast(a.sku as {{ dbt.type_string() }})                     as sku,
        -- Rule: refund quantity is negative, matching Shopify refunds. Amazon exports a
        -- positive quantity on Refund rows, so the sign is applied here.
        cast(case when a.transaction_type = 'Refund'
                  then -a.quantity_purchased
                  else a.quantity_purchased
             end as integer)                                       as quantity,
        -- Rule: Principal is the GST-inclusive item price; Amazon's sign is kept
        -- (Refund Principal is already negative). Ex GST = amount / (1 + gst_rate).
        cast(
            a.amount / (1 + cast({{ var('gst_rate') }} as decimal(5, 4)))
            as decimal(18, 6)
        )                                                          as revenue_ex_gst,
        -- Rule: COGS only on Order rows; refunded stock is written off (client rule).
        cast(case when a.transaction_type = 'Order'
                  then a.quantity_purchased * p.unit_cost_ex_gst
                  else 0
             end as decimal(18, 6))                                as cogs
    from amazon a
    left join products p
        on p.sku = a.sku
    -- Rule: only Principal lines are revenue; Commission and FBA fees are channel fees.
    where a.amount_description = 'Principal'

)

select * from shopify_sales
union all
select * from shopify_refunds
union all
select * from amazon_principal
