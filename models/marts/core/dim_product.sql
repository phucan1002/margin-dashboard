-- Grain: one row per product (sku). Current price and cost only (no history in the source).

select
    sku,
    product_name,
    category,
    retail_price_inc_gst,
    unit_cost_ex_gst
from {{ ref('stg_products') }}
