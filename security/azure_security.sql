/*
  Azure SQL security for the Southbank Homewares warehouse. T-SQL only.
  Idempotent: safe to re-run. Run as the Entra admin with:
      python scripts/run_azure_sql.py security/azure_security.sql
  The runner executes every batch (separated by GO) in ONE transaction and rolls back
  if any batch fails.

  What it sets up (see docs/SECURITY.md):
    1. Schemas security (RLS objects) and analytics (marts; normally created by dbt).
    2. Role dashboard_reader: SELECT on schema analytics only, explicit DENY on raw.
       Only marts live in analytics; staging/intermediate/seeds/snapshots are in their
       own schemas (dbt_project.yml), so no view in analytics reads raw tables.
    3. dashboard_app: a database user WITHOUT LOGIN in dashboard_reader. The dashboard
       and scripts/check_security.py impersonate it (EXECUTE AS USER), because the Entra
       admin is db_owner and therefore exempt from RLS.
    4. Row-level security predicate functions. The POLICIES themselves are created by
       dbt post-hooks (macros/row_level_security.sql) after every table rebuild; this
       script only preserves any that exist while it replaces the functions.
    5. Dynamic data masking on raw.employees (full_name, hourly_rate).
*/

-- 1. Schemas ---------------------------------------------------------------------------
IF SCHEMA_ID(N'security') IS NULL EXEC(N'CREATE SCHEMA [security]');
IF SCHEMA_ID(N'analytics') IS NULL EXEC(N'CREATE SCHEMA [analytics]');
GO

-- 2. Reader role -----------------------------------------------------------------------
IF DATABASE_PRINCIPAL_ID(N'dashboard_reader') IS NULL CREATE ROLE [dashboard_reader];
GRANT SELECT ON SCHEMA::[analytics] TO [dashboard_reader];
-- Explicit DENY so a later broad grant (e.g. db_datareader) cannot expose raw data.
IF SCHEMA_ID(N'raw') IS NOT NULL DENY SELECT ON SCHEMA::[raw] TO [dashboard_reader];
GO

-- 3. Application/test user -------------------------------------------------------------
IF DATABASE_PRINCIPAL_ID(N'dashboard_app') IS NULL CREATE USER [dashboard_app] WITHOUT LOGIN;
-- Default schema analytics: the dashboard's SQL uses unqualified mart names (as on
-- DuckDB, where they resolve to main), so the same SQL text runs on both backends.
ALTER USER [dashboard_app] WITH DEFAULT_SCHEMA = [analytics];
IF IS_ROLEMEMBER(N'dashboard_reader', N'dashboard_app') = 0
    ALTER ROLE [dashboard_reader] ADD MEMBER [dashboard_app];
GO

-- 4. RLS predicate functions -----------------------------------------------------------
-- A schema-bound function cannot be altered while a security policy uses it. Save the
-- existing policies (created by dbt post-hooks), drop them, replace the functions, then
-- recreate exactly the saved policies. All inside the runner's single transaction, so no
-- table is ever readable without its policy.
IF OBJECT_ID(N'tempdb..#rls_policies') IS NOT NULL DROP TABLE #rls_policies;
SELECT
    p.name                                   AS policy_name,
    OBJECT_SCHEMA_NAME(sp.target_object_id)  AS table_schema,
    OBJECT_NAME(sp.target_object_id)         AS table_name,
    sp.predicate_definition                  AS predicate_definition
INTO #rls_policies
FROM sys.security_policies AS p
JOIN sys.security_predicates AS sp ON sp.object_id = p.object_id
WHERE p.schema_id = SCHEMA_ID(N'security');

DECLARE @drop nvarchar(max) = N'';
SELECT @drop = @drop + N'DROP SECURITY POLICY [security].' + QUOTENAME(name) + N';'
FROM sys.security_policies
WHERE schema_id = SCHEMA_ID(N'security');
EXEC sp_executesql @drop;
GO

/*
  Location predicate. A row is visible when ANY of:
    - the caller is db_owner (dbt builds and tests, the Entra admin): without this, dbt
      would read 0 rows from upstream marts and build empty tables;
    - SESSION_CONTEXT(N'role') = 'finance';
    - the row's location is in SESSION_CONTEXT(N'allowed_locations'), a comma-separated
      list (spaces around commas ignored).
  No session context -> no rows (for everyone except db_owner).
*/
CREATE OR ALTER FUNCTION [security].[fn_location_access](@location nvarchar(100))
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS access_granted
    WHERE IS_ROLEMEMBER(N'db_owner') = 1
       OR CAST(SESSION_CONTEXT(N'role') AS nvarchar(50)) = N'finance'
       OR EXISTS (
            SELECT 1
            FROM STRING_SPLIT(CAST(SESSION_CONTEXT(N'allowed_locations') AS nvarchar(4000)), N',') AS allowed
            WHERE LTRIM(RTRIM(allowed.value)) = @location
       );
GO

/*
  Finance-only predicate, for confidential marts (individual pay rates, payroll). It takes
  a column only because a predicate function must be bound to the table; the value is
  not used. nvarchar(max), not sql_variant: varchar(max) columns cannot convert to
  sql_variant. Visible to db_owner and to SESSION_CONTEXT(N'role') = 'finance' only.
*/
CREATE OR ALTER FUNCTION [security].[fn_finance_only](@unused nvarchar(max))
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS access_granted
    WHERE IS_ROLEMEMBER(N'db_owner') = 1
       OR CAST(SESSION_CONTEXT(N'role') AS nvarchar(50)) = N'finance';
GO

DECLARE @create nvarchar(max) = N'';
SELECT @create = @create
    + N'CREATE SECURITY POLICY [security].' + QUOTENAME(policy_name)
    -- sys.security_predicates stores the definition wrapped in parentheses, e.g.
    -- ([security].[fn_location_access]([location])); ADD FILTER PREDICATE needs it without.
    + N' ADD FILTER PREDICATE ' + SUBSTRING(predicate_definition, 2, LEN(predicate_definition) - 2)
    + N' ON ' + QUOTENAME(table_schema) + N'.' + QUOTENAME(table_name)
    + N' WITH (STATE = ON, SCHEMABINDING = ON);'
FROM #rls_policies;
EXEC sp_executesql @create;
DROP TABLE #rls_policies;
GO

-- 5. Dynamic data masking on raw.employees ---------------------------------------------
-- Masks apply to anyone without UNMASK (db_owner / the Entra admin can always unmask).
-- dashboard_reader cannot read raw at all; masking protects any future role that can.
IF OBJECT_ID(N'raw.employees') IS NOT NULL
BEGIN
    IF NOT EXISTS (SELECT 1 FROM sys.masked_columns
                   WHERE object_id = OBJECT_ID(N'raw.employees') AND name = N'full_name')
        ALTER TABLE [raw].[employees]
            ALTER COLUMN [full_name] ADD MASKED WITH (FUNCTION = 'partial(1,"XXXX",0)');
    IF NOT EXISTS (SELECT 1 FROM sys.masked_columns
                   WHERE object_id = OBJECT_ID(N'raw.employees') AND name = N'hourly_rate')
        ALTER TABLE [raw].[employees]
            ALTER COLUMN [hourly_rate] ADD MASKED WITH (FUNCTION = 'default()');
END
GO
