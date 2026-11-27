-- Grain: one row per fee line - a Stripe charge fee, or an Amazon ItemFees line
-- (Commission / FBA fee on an order, or a Commission refund).
-- fee_amount is a positive cost; a refunded fee is negative and reduces fees.

with stripe as (

    select * from {{ ref('stg_stripe__balance_transactions') }}

),

amazon as (

    select * from {{ ref('stg_amazon__settlement') }}

),

order_lines as (

    select * from {{ ref('stg_shopify__order_lines') }}

),

state_location as (

    select * from {{ ref('state_fulfilment_location') }}

),

-- One row per Shopify order with its fulfilment location. A Stripe charge is per order,
-- order lines are per line, so collapse to the order first; otherwise a multi-line order
-- would repeat its fee once per line. (The unique test on source_ref guards this; an
-- order whose lines shipped to states with different locations would also fail it.)
order_location as (

    select distinct
        ol.order_id,
        sl.location
    from order_lines ol
    left join state_location sl
        on sl.shipping_province = ol.shipping_province

),

stripe_fees as (

    select
        s.transaction_date                                   as event_date,
        cast('Shopify' as {{ dbt.type_string() }})           as channel,
        -- Rule: a Stripe fee belongs to the location that fulfils the order it was charged on.
        cast(ol.location as {{ dbt.type_string() }})         as location,
        -- Rule: Stripe fees post to Xero account 404 Merchant Fees.
        cast('404' as {{ dbt.type_string() }})               as account_code,
        cast('Stripe fee' as {{ dbt.type_string() }})        as fee_type,
        cast(s.transaction_id as {{ dbt.type_string() }})    as source_ref,
        cast(s.order_id as {{ dbt.type_string() }})          as order_id,
        -- Stripe exports fee as a positive number, already a cost; no sign change.
        cast(s.fee as decimal(18, 6))                        as fee_amount
    from stripe s
    left join order_location ol
        on ol.order_id = s.order_id
    -- Rule: only 'charge' transactions carry a processing fee here. Refunds have fee 0
    -- (Stripe does not return the fee) and payouts are bank transfers, not costs.
    where s.transaction_type = 'charge'

),

amazon_fees as (

    select
        a.posted_date                                        as event_date,
        cast('Amazon' as {{ dbt.type_string() }})            as channel,
        -- Rule: all Amazon orders are fulfilled by Amazon FBA.
        cast('Amazon FBA' as {{ dbt.type_string() }})        as location,
        -- Rule: Amazon fees post to Xero account 405 Amazon Selling Fees.
        cast('405' as {{ dbt.type_string() }})               as account_code,
        cast(a.amount_description as {{ dbt.type_string() }}) as fee_type,
        cast(a.settlement_line_id as {{ dbt.type_string() }}) as source_ref,
        cast(a.order_id as {{ dbt.type_string() }})          as order_id,
        -- Rule: Amazon shows fees as negative amounts (money taken from the seller); flip
        -- the sign so fees are positive costs. A Commission refund is positive in Amazon's
        -- file, so it becomes negative here and reduces total fees.
        cast(-a.amount as decimal(18, 6))                    as fee_amount
    from amazon a
    -- Rule: ItemFees lines are the channel fees (Commission, FBA per-unit fee).
    -- ItemPrice (Principal) is revenue and is handled in int_sales_events.
    where a.amount_type = 'ItemFees'

)

select * from stripe_fees
union all
select * from amazon_fees
