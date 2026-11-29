-- Grain: one row per month × location × account_code - the grain of the Xero P&L
-- (stg_xero__profit_and_loss), so the two can be compared row for row.
-- This is the ONLY place money is rounded: facts are summed unrounded, then the monthly
-- total is rounded to 2 decimals (CLAUDE.md data rules).
-- Signs follow Xero: revenue and costs are both positive amounts.

with dates as (

    select date_day, month_key from {{ ref('dim_date') }}

),

lines as (

    -- Revenue (200/201)
    select f.event_date as event_date, f.location, f.revenue_account_code as account_code,
           f.revenue_ex_gst as amount
    from {{ ref('fct_sales') }} f

    union all

    -- COGS (310)
    select f.event_date, f.location, f.cogs_account_code, f.cogs
    from {{ ref('fct_sales') }} f

    union all

    -- Channel fees (404/405)
    select f.event_date, f.location, f.account_code, f.fee_amount
    from {{ ref('fct_channel_fees') }} f

    union all

    -- Wages (477)
    select f.shift_date, f.location, f.wage_account_code, f.wage_cost
    from {{ ref('fct_labour_shifts') }} f

    union all

    -- Superannuation (478)
    select f.shift_date, f.location, f.super_account_code, f.super_cost
    from {{ ref('fct_labour_shifts') }} f

),

summed as (

    select
        d.month_key    as month,
        l.location,
        l.account_code,
        sum(l.amount)  as amount_unrounded
    from lines l
    -- Inner join to dim_date: every fact date is tested to exist in dim_date, so no rows drop.
    inner join dates d
        on d.date_day = l.event_date
    group by d.month_key, l.location, l.account_code

)

select
    concat(s.month, '|', s.location, '|', s.account_code) as pnl_line_id,
    s.month,
    s.location,
    s.account_code,
    a.account_name,
    a.account_class,
    -- Rounded once, on the monthly total. Standard ROUND (half away from zero); see
    -- docs/reconciliation_issues.md #2 for the open half-to-even question.
    cast(round(s.amount_unrounded, 2) as decimal(12, 2)) as amount
from summed s
left join {{ ref('dim_account') }} a
    on a.account_code = s.account_code
