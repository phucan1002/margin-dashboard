-- Grain: one row per pay run × employee found in EITHER the timesheet-based labour cost
-- (fct_labour_shifts) or the payroll export (stg_payroll__lines).
-- Compares wages and super separately.

with payroll as (

    select * from {{ ref('stg_payroll__lines') }}

),

-- One row per completed pay run with its period. Only shifts inside one of these periods
-- are compared: shifts after the last period_end (e.g. 29-30 June) have not been paid yet.
pay_runs as (

    select distinct pay_run_id, period_start, period_end
    from payroll

),

shift_cost as (

    select
        pr.pay_run_id,
        s.employee_id,
        sum(s.wage_cost)  as timesheet_wages,
        sum(s.super_cost) as timesheet_super
    from {{ ref('fct_labour_shifts') }} s
    -- Rule: a shift belongs to the pay run whose period contains its shift_date.
    inner join pay_runs pr
        on  s.shift_date >= pr.period_start
        and s.shift_date <= pr.period_end
    group by pr.pay_run_id, s.employee_id

),

payroll_cost as (

    select
        pay_run_id,
        employee_id,
        -- Rule: wages = every earnings line except SUPER (ORDINARY, SATURDAY, SUNDAY).
        sum(case when earnings_type <> 'SUPER' then amount else 0 end) as payroll_wages,
        sum(case when earnings_type =  'SUPER' then amount else 0 end) as payroll_super
    from payroll
    group by pay_run_id, employee_id

),

joined as (

    select
        coalesce(s.pay_run_id, p.pay_run_id)           as pay_run_id,
        coalesce(s.employee_id, p.employee_id)         as employee_id,
        cast(s.timesheet_wages as decimal(18, 6))      as timesheet_wages,
        p.payroll_wages,
        cast(coalesce(s.timesheet_wages, 0) - coalesce(p.payroll_wages, 0) as decimal(18, 6)) as wage_difference,
        cast(s.timesheet_super as decimal(18, 6))      as timesheet_super,
        p.payroll_super,
        cast(coalesce(s.timesheet_super, 0) - coalesce(p.payroll_super, 0) as decimal(18, 6)) as super_difference
    from shift_cost s
    full outer join payroll_cost p
        on  p.pay_run_id  = s.pay_run_id
        and p.employee_id = s.employee_id

)

select
    j.*,
    -- Rule: Matched only when both sides exist and BOTH wage and super differences are
    -- within payroll_tolerance. Payroll rounds per employee per pay run; we do not.
    cast(case
             when j.timesheet_wages is not null
              and j.payroll_wages is not null
              and abs(j.wage_difference)  <= cast({{ var('payroll_tolerance') }} as decimal(12, 2))
              and abs(j.super_difference) <= cast({{ var('payroll_tolerance') }} as decimal(12, 2))
             then 'Matched'
             else 'INVESTIGATE'
         end as {{ dbt.type_string() }}) as status
from joined j
