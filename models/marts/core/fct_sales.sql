-- Grain: one row per sale or refund event per product line - a Shopify order line, a
-- Shopify refund, or an Amazon Principal line. Money ex GST, unrounded.

with events as (

    select * from {{ ref('int_sales_events') }}

)

select
    -- Key: source_ref is unique only within a channel, so prefix the channel.
    concat(channel, '|', source_ref)                 as sales_event_key,
    event_date,                                       -- FK dim_date.date_day
    location,                                         -- FK dim_location.location
    sku,                                              -- FK dim_product.sku
    -- Rule: revenue posts to 200 Sales - Shopify or 201 Sales - Amazon by channel.
    cast(case channel
             when 'Shopify' then '200'
             when 'Amazon'  then '201'
         end as {{ dbt.type_string() }})              as revenue_account_code,  -- FK dim_account
    -- Rule: COGS always posts to 310 Cost of Goods Sold.
    cast('310' as {{ dbt.type_string() }})            as cogs_account_code,     -- FK dim_account
    channel,
    event_type,
    source_ref,
    quantity,
    revenue_ex_gst,
    cogs
from events
