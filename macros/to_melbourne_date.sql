{#
  to_melbourne_date(utc_iso_string)

  Input : text like '2026-01-01T06:52:16Z' (ISO 8601, UTC, as exported by Shopify).
  Output: DATE - the calendar date in Melbourne (AEDT UTC+11 / AEST UTC+10, DST-aware).

  The format is parsed explicitly; a value in any other shape raises an error
  instead of silently becoming NULL or being guessed.
#}
{% macro to_melbourne_date(utc_iso_string) %}
  {{ return(adapter.dispatch('to_melbourne_date', 'southbank_analytics')(utc_iso_string)) }}
{% endmacro %}

{# DuckDB: strptime gives a naive timestamp; timezone('UTC', ...) marks it as UTC;
   timezone('Australia/Melbourne', ...) converts to Melbourne local time (ICU extension). #}
{% macro duckdb__to_melbourne_date(utc_iso_string) %}
  cast(timezone('Australia/Melbourne', timezone('UTC', strptime({{ utc_iso_string }}, '%Y-%m-%dT%H:%M:%SZ'))) as date)
{% endmacro %}

{# T-SQL: drop the trailing 'Z', parse with style 126 (ISO 8601), mark as UTC, then
   convert to the Windows zone 'AUS Eastern Standard Time' (Canberra/Melbourne/Sydney, DST-aware). #}
{% macro sqlserver__to_melbourne_date(utc_iso_string) %}
  cast(convert(datetime2(0), left({{ utc_iso_string }}, 19), 126) at time zone 'UTC' at time zone 'AUS Eastern Standard Time' as date)
{% endmacro %}
