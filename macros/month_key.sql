{#
  month_key(date_col)

  Input : a DATE (or timestamp).
  Output: text 'YYYY-MM', e.g. '2026-01' - the same shape as the month column in the
          Xero P&L, so results can be joined to Xero for reconciliation.
#}
{% macro month_key(date_col) %}
  {{ return(adapter.dispatch('month_key', 'southbank_analytics')(date_col)) }}
{% endmacro %}

{% macro duckdb__month_key(date_col) %}
  strftime({{ date_col }}, '%Y-%m')
{% endmacro %}

{# T-SQL: style 126 renders 'yyyy-mm-ddThh:...'; char(7) keeps 'yyyy-mm'.
   Avoids FORMAT(), which is much slower on SQL Server. #}
{% macro sqlserver__month_key(date_col) %}
  convert(char(7), {{ date_col }}, 126)
{% endmacro %}
