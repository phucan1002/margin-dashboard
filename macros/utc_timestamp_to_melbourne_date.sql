{#
  utc_timestamp_to_melbourne_date(utc_ts)

  Input : a TIMESTAMP holding UTC time with no zone attached (e.g. output of from_unix_seconds).
  Output: DATE - the calendar date in Melbourne (AEDT UTC+11 / AEST UTC+10, DST-aware).
  Same conversion as to_melbourne_date, but for a timestamp instead of ISO text.
#}
{% macro utc_timestamp_to_melbourne_date(utc_ts) %}
  {{ return(adapter.dispatch('utc_timestamp_to_melbourne_date', 'southbank_analytics')(utc_ts)) }}
{% endmacro %}

{% macro duckdb__utc_timestamp_to_melbourne_date(utc_ts) %}
  cast(timezone('Australia/Melbourne', timezone('UTC', {{ utc_ts }})) as date)
{% endmacro %}

{% macro sqlserver__utc_timestamp_to_melbourne_date(utc_ts) %}
  cast({{ utc_ts }} at time zone 'UTC' at time zone 'AUS Eastern Standard Time' as date)
{% endmacro %}
