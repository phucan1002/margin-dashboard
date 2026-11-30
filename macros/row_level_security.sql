{#
  Row-level security (RLS) policies for mart tables. Azure SQL only; no-ops on DuckDB.
  Used as the marts' pre-hook and post-hook (dbt_project.yml).

  Why hooks: dbt-sqlserver rebuilds a table by renaming the old one to a backup,
  renaming the new copy into place and dropping the backup. A security policy is
  schema-bound to its table, so it blocks that rename/drop and would not carry over to the
  new table anyway. The pre-hook drops this table's policy, the post-hook creates it on the
  new table. dbt runs both hooks inside the SAME transaction as the swap, so readers never
  see the rebuilt table without its policy.

  Which predicate (functions created by security/azure_security.sql):
    - meta rls: finance_only           -> security.fn_finance_only   (pay rates, payroll)
    - otherwise, a `location` column    -> security.fn_location_access(location)
    - otherwise                         -> no policy (reference data: dates, products, accounts)
#}

{% macro rls_drop_policy() %}
    {{ return(adapter.dispatch('rls_drop_policy', 'southbank_analytics')()) }}
{% endmacro %}

{% macro default__rls_drop_policy() %}{% endmacro %}

{% macro sqlserver__rls_drop_policy() %}
    {%- if execute and model.config.materialized == 'table' -%}
        drop security policy if exists [security].[rls_{{ this.identifier }}]
    {%- endif -%}
{% endmacro %}


{% macro rls_create_policy() %}
    {{ return(adapter.dispatch('rls_create_policy', 'southbank_analytics')()) }}
{% endmacro %}

{% macro default__rls_create_policy() %}{% endmacro %}

{% macro sqlserver__rls_create_policy() %}
    {%- if execute and model.config.materialized == 'table' -%}
        {%- set mode = (model.config.get('meta') or {}).get('rls') -%}
        {%- set columns = adapter.get_columns_in_relation(this) | map(attribute='name') | map('lower') | list -%}
        {%- if mode == 'finance_only' -%}
            {%- set predicate = '[security].[fn_finance_only]([' ~ columns[0] ~ '])' -%}
        {%- elif 'location' in columns -%}
            {%- set predicate = '[security].[fn_location_access]([location])' -%}
        {%- else -%}
            {%- set predicate = none -%}
        {%- endif -%}
        {%- if predicate -%}
            create security policy [security].[rls_{{ this.identifier }}]
                add filter predicate {{ predicate }}
                on {{ this.include(database=False) }}
                with (state = on, schemabinding = on)
        {%- endif -%}
    {%- endif -%}
{% endmacro %}
