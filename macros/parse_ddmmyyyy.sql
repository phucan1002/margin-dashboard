{#
  parse_ddmmyyyy(col)

  Input : text like '01.02.2026' (day.month.year, dot-separated, as in the Amazon settlement).
  Output: DATE (that example is 1 February 2026).

  Explicit format: any other shape raises an error rather than being guessed.
#}
{% macro parse_ddmmyyyy(col) %}
  {{ return(adapter.dispatch('parse_ddmmyyyy', 'southbank_analytics')(col)) }}
{% endmacro %}

{% macro duckdb__parse_ddmmyyyy(col) %}
  cast(strptime({{ col }}, '%d.%m.%Y') as date)
{% endmacro %}

{# T-SQL: style 104 is the 'German' format dd.mm.yyyy. #}
{% macro sqlserver__parse_ddmmyyyy(col) %}
  convert(date, {{ col }}, 104)
{% endmacro %}
