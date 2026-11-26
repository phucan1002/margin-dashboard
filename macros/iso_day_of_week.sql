{#
  iso_day_of_week(date_col)

  Input : a DATE (or timestamp).
  Output: integer 1-7, Monday = 1 ... Saturday = 6, Sunday = 7 (ISO 8601).
#}
{% macro iso_day_of_week(date_col) %}
  {{ return(adapter.dispatch('iso_day_of_week', 'southbank_analytics')(date_col)) }}
{% endmacro %}

{% macro duckdb__iso_day_of_week(date_col) %}
  isodow({{ date_col }})
{% endmacro %}

{# T-SQL: DATEPART(weekday) depends on the server/session SET DATEFIRST setting.
   Adding @@DATEFIRST cancels that out, so the result is ISO for any setting. #}
{% macro sqlserver__iso_day_of_week(date_col) %}
  ((datepart(weekday, {{ date_col }}) + @@datefirst - 2) % 7 + 1)
{% endmacro %}
