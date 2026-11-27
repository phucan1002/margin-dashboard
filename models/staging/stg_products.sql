-- Grain: one row per product (sku). Current price and cost only; no history in the export.

with source as (

    select * from {{ source('raw', 'products') }}

)

select
    cast(sku                  as {{ dbt.type_string() }}) as sku,
    cast(product_name         as {{ dbt.type_string() }}) as product_name,
    cast(category             as {{ dbt.type_string() }}) as category,
    cast(retail_price_inc_gst as decimal(10, 2))           as retail_price_inc_gst,
    cast(unit_cost_ex_gst     as decimal(10, 2))           as unit_cost_ex_gst
from source
