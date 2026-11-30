/*
  Azure SQL security for the Southbank Homewares warehouse. T-SQL only.
  Idempotent: safe to re-run. Run as the Entra admin with:
      python scripts/run_azure_sql.py security/azure_security.sql
  The runner executes every batch (separated by GO) in ONE transaction and rolls back
  if any batch fails.

  What it sets up (see docs/SECURITY.md):
    1. All schemas: security (RLS objects), raw (loader), analytics (marts) and the
       analytics_* schemas dbt uses (dbt_project.yml). Created here, owned by dbo, so the
       CI identity never needs CREATE SCHEMA.
    2. Role dashboard_reader: SELECT on schema analytics only, explicit DENY on raw.
       Only marts live in analytics; staging/intermediate/seeds/snapshots are in their
       own schemas (dbt_project.yml), so no view in analytics reads raw tables.
    3. dashboard_app: a database user WITHOUT LOGIN in dashboard_reader. The dashboard
       and scripts/check_security.py impersonate it (EXECUTE AS USER), because the Entra
       admin is db_owner and therefore exempt from RLS.
    4. Row-level security predicate functions. The POLICIES themselves are created by
       dbt post-hooks (macros/row_level_security.sql) after every table rebuild; this
       script only preserves any that exist while it replaces the functions.
    5. Dynamic data masking on raw.employees (full_name, hourly_rate), and mask_probe:
       a user WITHOUT LOGIN that can read raw.employees but not unmask it, which
       scripts/check_security.py impersonates to prove the masks work.
    6. Role southbank_etl for the CI identity id-southbank-ci (GitHub Actions, OIDC):
       exactly what scripts/load_to_azure.py, dbt and the check scripts need. Not db_owner.
*/

-- 1. Schemas ---------------------------------------------------------------------------
IF SCHEMA_ID(N'security') IS NULL EXEC(N'CREATE SCHEMA [security]');
IF SCHEMA_ID(N'raw') IS NULL EXEC(N'CREATE SCHEMA [raw]');
IF SCHEMA_ID(N'analytics') IS NULL EXEC(N'CREATE SCHEMA [analytics]');
IF SCHEMA_ID(N'analytics_staging') IS NULL EXEC(N'CREATE SCHEMA [analytics_staging]');
IF SCHEMA_ID(N'analytics_intermediate') IS NULL EXEC(N'CREATE SCHEMA [analytics_intermediate]');
IF SCHEMA_ID(N'analytics_seeds') IS NULL EXEC(N'CREATE SCHEMA [analytics_seeds]');
IF SCHEMA_ID(N'analytics_snapshots') IS NULL EXEC(N'CREATE SCHEMA [analytics_snapshots]');
GO

-- ETL role (granted in section 6; created here because the RLS predicates name it).
IF DATABASE_PRINCIPAL_ID(N'southbank_etl') IS NULL CREATE ROLE [southbank_etl];
GO

-- 2. Reader role -----------------------------------------------------------------------
IF DATABASE_PRINCIPAL_ID(N'dashboard_reader') IS NULL CREATE ROLE [dashboard_reader];
GRANT SELECT ON SCHEMA::[analytics] TO [dashboard_reader];
-- Explicit DENY so a later broad grant (e.g. db_datareader) cannot expose raw data.
DENY SELECT ON SCHEMA::[raw] TO [dashboard_reader];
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
    - the caller is db_owner (the Entra admin) or in southbank_etl (the CI identity):
      dbt runs as one of these, and without this it would read 0 rows from upstream
      marts and build empty tables;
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
       OR IS_ROLEMEMBER(N'southbank_etl') = 1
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
  sql_variant. Visible to db_owner, southbank_etl and SESSION_CONTEXT(N'role') = 'finance'.
*/
CREATE OR ALTER FUNCTION [security].[fn_finance_only](@unused nvarchar(max))
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS access_granted
    WHERE IS_ROLEMEMBER(N'db_owner') = 1
       OR IS_ROLEMEMBER(N'southbank_etl') = 1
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

-- Masking probe: can read raw.employees, cannot unmask it. Only usable by impersonation
-- (EXECUTE AS USER), which only db_owner and southbank_etl are allowed (section 6).
IF DATABASE_PRINCIPAL_ID(N'mask_probe') IS NULL CREATE USER [mask_probe] WITHOUT LOGIN;
IF OBJECT_ID(N'raw.employees') IS NOT NULL GRANT SELECT ON [raw].[employees] TO [mask_probe];
GO

-- 6. CI identity (GitHub Actions) ---------------------------------------------------------
-- id-southbank-ci is a user-assigned managed identity; GitHub signs in as it with OIDC
-- (no secret). Least privilege: no db_owner, no CREATE SCHEMA, no user management.
IF DATABASE_PRINCIPAL_ID(N'id-southbank-ci') IS NULL
    CREATE USER [id-southbank-ci] FROM EXTERNAL PROVIDER;
IF IS_ROLEMEMBER(N'southbank_etl', N'id-southbank-ci') = 0
    ALTER ROLE [southbank_etl] ADD MEMBER [id-southbank-ci];

-- Loader and dbt: create, load, swap and drop tables/views in their schemas.
GRANT CREATE TABLE, CREATE VIEW TO [southbank_etl];
-- dbt-sqlserver reads sys.sql_expression_dependencies when it rebuilds a table (to find
-- dependent views). That catalog view needs VIEW DEFINITION on the database plus SELECT
-- on the view, which only db_owner has by default. VIEW DEFINITION exposes object
-- definitions (SQL code), not table data; RLS and masking are unaffected.
GRANT VIEW DEFINITION TO [southbank_etl];
GRANT SELECT ON sys.sql_expression_dependencies TO [southbank_etl];
GRANT SELECT, INSERT, UPDATE, DELETE, ALTER, REFERENCES ON SCHEMA::[raw] TO [southbank_etl];
GRANT SELECT, INSERT, UPDATE, DELETE, ALTER, REFERENCES ON SCHEMA::[analytics] TO [southbank_etl];
GRANT SELECT, INSERT, UPDATE, DELETE, ALTER, REFERENCES ON SCHEMA::[analytics_staging] TO [southbank_etl];
GRANT SELECT, INSERT, UPDATE, DELETE, ALTER, REFERENCES ON SCHEMA::[analytics_intermediate] TO [southbank_etl];
GRANT SELECT, INSERT, UPDATE, DELETE, ALTER, REFERENCES ON SCHEMA::[analytics_seeds] TO [southbank_etl];
GRANT SELECT, INSERT, UPDATE, DELETE, ALTER, REFERENCES ON SCHEMA::[analytics_snapshots] TO [southbank_etl];

-- dbt RLS hooks (macros/row_level_security.sql): drop and recreate policies, which live in
-- schema security and bind (SCHEMABINDING) to its predicate functions. Inherent limit:
-- whoever recreates policies can also drop them (docs/SECURITY.md, Known gaps).
-- CREATE SECURITY POLICY needs SELECT (not only REFERENCES) on the predicate function.
GRANT ALTER ANY SECURITY POLICY TO [southbank_etl];
GRANT ALTER, REFERENCES, SELECT ON SCHEMA::[security] TO [southbank_etl];

-- stg_employees casts hourly_rate to decimal; a masked value ('xxxx') would fail or be
-- copied into the marts. Names stay masked: no model or test reads full_name.
IF OBJECT_ID(N'raw.employees') IS NOT NULL
    GRANT UNMASK ON [raw].[employees]([hourly_rate]) TO [southbank_etl];

-- scripts/check_security.py: act as the dashboard user and as the masking probe.
GRANT IMPERSONATE ON USER::[dashboard_app] TO [southbank_etl];
GRANT IMPERSONATE ON USER::[mask_probe] TO [southbank_etl];
GO
