-- Returns one row per macro that gives the wrong answer. Zero rows = pass.
-- Runs on every target, so it also checks the sqlserver__ versions in Lesson 7.
select 'melbourne date, summer (UTC+11)' as failed_check
where case when {{ to_melbourne_date("'2025-12-31T13:44:43Z'") }} = cast('2026-01-01' as date) then 1 else 0 end = 0

union all
select 'melbourne date, winter (UTC+10)'
where case when {{ to_melbourne_date("'2026-06-30T15:30:00Z'") }} = cast('2026-07-01' as date) then 1 else 0 end = 0

union all
select 'dd.mm.yyyy is day first'
where case when {{ parse_ddmmyyyy("'01.02.2026'") }} = cast('2026-02-01' as date) then 1 else 0 end = 0

union all
select 'unix seconds'
where case when {{ from_unix_seconds("1767189363") }} = cast('2025-12-31 13:56:03' as {{ dbt.type_timestamp() }}) then 1 else 0 end = 0

union all
select 'month key'
where case when {{ month_key("cast('2026-03-15' as date)") }} = '2026-03' then 1 else 0 end = 0

union all
select 'iso day of week (Saturday = 6)'
where case when {{ iso_day_of_week("cast('2026-11-28' as date)") }} = 6 then 1 else 0 end = 0
