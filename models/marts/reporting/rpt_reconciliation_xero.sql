-- Grain: one row per month × location × account_code found in EITHER our P&L
-- (rpt_pnl_lines) or the client's Xero P&L. FULL OUTER JOIN so a line missing on
-- either side still appears.

with dashboard as (

    select month, location, account_code, account_name, amount
    from {{ ref('rpt_pnl_lines') }}

),

xero as (

    select month, location, account_code, account_name, amount
    from {{ ref('stg_xero__profit_and_loss') }}

),

joined as (

    select
        coalesce(d.month, x.month)                 as month,
        coalesce(d.location, x.location)           as location,
        coalesce(d.account_code, x.account_code)   as account_code,
        coalesce(d.account_name, x.account_name)   as account_name,
        d.amount                                   as dashboard_amount,
        x.amount                                   as xero_amount,
        -- A missing side counts as 0 for the difference, so its full value shows.
        coalesce(d.amount, 0) - coalesce(x.amount, 0) as difference
    from dashboard d
    full outer join xero x
        on  x.month        = d.month
        and x.location     = d.location
        and x.account_code = d.account_code

),

-- Only APPROVED exceptions (reason and approver present) can explain a difference.
exceptions as (

    select month, location, account_code, expected_difference, reason, approved_by, approved_on
    from {{ ref('reconciliation_exceptions') }}
    where reason is not null
      and approved_by is not null
      and approved_on is not null

)

select
    concat(j.month, '|', j.location, '|', j.account_code) as recon_line_id,
    j.month,
    j.location,
    j.account_code,
    j.account_name,
    j.dashboard_amount,
    j.xero_amount,
    j.difference,
    e.expected_difference,
    e.reason          as exception_reason,
    e.approved_by     as exception_approved_by,
    -- Rule, checked in order:
    --   Matched     - both sides exist and the difference is within tolerance.
    --   Explained   - an approved exception exists for this line and the actual difference
    --                 equals its expected_difference within tolerance. The models are NOT
    --                 adjusted; the difference stays visible with its reason.
    --   INVESTIGATE - anything else, including a line missing from either side, or an
    --                 exception whose expected difference no longer matches.
    -- "case when <good> ... else INVESTIGATE" so any NULL falls to INVESTIGATE.
    cast(case
             when j.dashboard_amount is not null
              and j.xero_amount is not null
              and abs(j.difference) <= cast({{ var('reconciliation_tolerance') }} as decimal(12, 2))
             then 'Matched'
             when abs(j.difference - e.expected_difference)
                  <= cast({{ var('reconciliation_tolerance') }} as decimal(12, 2))
             then 'Explained'
             else 'INVESTIGATE'
         end as {{ dbt.type_string() }})           as status
from joined j
left join exceptions e
    on  e.month        = j.month
    and e.location     = j.location
    and e.account_code = j.account_code
