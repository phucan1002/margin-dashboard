-- Grain: one row per paid (APPROVED) Deputy timesheet.
-- Labour cost = wages (with weekend penalty multiplier) + superannuation on those wages.
-- Money is unrounded DECIMAL(18,6); round only in reporting models.

with timesheets as (

    select * from {{ ref('stg_deputy__timesheets') }}

),

employees as (

    select * from {{ ref('stg_employees') }}

),

penalty_rates as (

    select * from {{ ref('penalty_rates') }}

),

approved as (

    select
        t.*,
        {{ iso_day_of_week('t.shift_date') }} as iso_day_of_week
    from timesheets t
    -- Rule 1: only APPROVED timesheets are paid. PENDING and REJECTED are excluded.
    where t.status = 'APPROVED'

),

costed as (

    select
        a.timesheet_id,
        a.employee_id,
        -- Rule 2: location comes from the TIMESHEET (where the shift was worked), not
        -- from the employee master - stg_employees.current_location has no history.
        a.location,
        a.shift_date,
        a.iso_day_of_week,
        -- Rule 3: weekend penalty multiplier from the penalty_rates seed, matched on the
        -- ISO day of week of the shift (1 = Mon ... 6 = Sat, 7 = Sun).
        pr.earnings_type,
        pr.multiplier,
        a.paid_minutes,
        cast(a.paid_minutes as decimal(18, 6)) / 60          as paid_hours,
        e.hourly_rate
    from approved a
    -- LEFT JOINs so a missing employee or day shows up as NULL and fails a not_null test.
    left join employees e
        on e.employee_id = a.employee_id
    left join penalty_rates pr
        on pr.iso_day_of_week = a.iso_day_of_week

),

final as (

    select
        timesheet_id,
        employee_id,
        location,
        shift_date,
        iso_day_of_week,
        earnings_type,
        multiplier,
        paid_minutes,
        cast(paid_hours as decimal(18, 6))                       as paid_hours,
        hourly_rate,
        -- Rule 4a: wage cost = paid hours x hourly rate x penalty multiplier.
        -- Multiply before dividing minutes by 60 to keep the decimal exact.
        cast(paid_minutes * hourly_rate * multiplier / 60 as decimal(18, 6)) as wage_cost
    from costed

)

select
    *,
    -- Rule 4b: super = wage cost x super_rate (super is paid on all wages,
    -- including weekend penalties).
    cast(wage_cost * cast({{ var('super_rate') }} as decimal(5, 4)) as decimal(18, 6)) as super_cost
from final
