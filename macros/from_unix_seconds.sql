{#
  from_unix_seconds(col)

  Input : text or integer holding seconds since 1970-01-01 00:00:00 UTC (e.g. Stripe '1767189363').
  Output: TIMESTAMP in UTC, with no time zone attached (DuckDB TIMESTAMP / T-SQL datetime2(0)).
          It is NOT converted to Melbourne time.
#}
{% macro from_unix_seconds(col) %}
  {{ return(adapter.dispatch('from_unix_seconds', 'southbank_analytics')(col)) }}
{% endmacro %}

{# DuckDB: make_timestamp(microseconds) returns a naive TIMESTAMP, avoiding the
   TIMESTAMPTZ (session-time-zone dependent) result of to_timestamp(). #}
{% macro duckdb__from_unix_seconds(col) %}
  make_timestamp(cast({{ col }} as bigint) * 1000000)
{% endmacro %}

{# T-SQL: add the seconds to the epoch. DATEADD takes an int, which holds seconds
   up to 2038-01-19; fine for this data. #}
{% macro sqlserver__from_unix_seconds(col) %}
  dateadd(second, cast({{ col }} as int), cast('1970-01-01T00:00:00' as datetime2(0)))
{% endmacro %}
