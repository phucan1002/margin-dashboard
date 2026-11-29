-- Every Shopify order must have exactly one Stripe charge, for the same amount
-- (order total inc GST = sum of its lines' net_sales_inc_gst), and every Stripe charge
-- must belong to a Shopify order.
-- FULL OUTER JOIN catches both orders without a charge and charges without an order.
-- "case when <all good> then 0 else 1" so any NULL from the outer join fails.
-- Returns one row per failing order; passes when none come back.

with orders as (

    select order_id, sum(net_sales_inc_gst) as order_amount
    from {{ ref('stg_shopify__order_lines') }}
    group by order_id

),

charges as (

    select order_id, count(*) as charge_count, sum(amount) as charge_amount
    from {{ ref('stg_stripe__balance_transactions') }}
    where transaction_type = 'charge'
    group by order_id

)

select
    coalesce(o.order_id, c.order_id) as order_id,
    o.order_amount,
    c.charge_count,
    c.charge_amount
from orders o
full outer join charges c
    on c.order_id = o.order_id
where case
          when c.charge_count = 1 and c.charge_amount = o.order_amount then 0
          else 1
      end = 1
