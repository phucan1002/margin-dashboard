-- Grain: one row per fee transaction - a Stripe charge fee, or one Amazon ItemFees line
-- (Commission, FBA per-unit fee, or a Commission refund; an Amazon order has several).
-- fee_amount is a positive cost; refunded fees are negative. Unrounded.

with fees as (

    select * from {{ ref('int_channel_fees') }}

)

select
    -- Key: source_ref is unique only within a channel, so prefix the channel.
    concat(channel, '|', source_ref) as fee_key,
    event_date,                       -- FK dim_date.date_day
    location,                         -- FK dim_location.location
    account_code,                     -- FK dim_account.account_code (404 / 405)
    channel,
    fee_type,
    order_id,
    source_ref,
    fee_amount
from fees
