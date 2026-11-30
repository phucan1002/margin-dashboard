"""Prove the Azure SQL security set up by security/azure_security.sql and the dbt RLS hooks.

Connects through dashboard/azure_warehouse.connect_reader - the same code the dashboard
uses with WAREHOUSE=azure (low-privilege dashboard_app user + read-only session context).

Checks (exit 1 if any fails):
  1. Every expected row-level security policy exists, is enabled and uses the right
     predicate function.
  2. Melbourne manager -> location marts return only Melbourne rows; finance-only marts
     return no rows.
  3. No session context -> every protected mart returns 0 rows.
  4. Finance -> every protected mart returns all rows (same count as unfiltered).
  5. Reference marts (no location) are readable in every scenario.
  6. dashboard_reader cannot read raw tables or staging views (permission denied).
  7. Read-only session context cannot be changed.
  8. Dynamic data masking on raw.employees: mask_probe (SELECT on that table, no UNMASK;
     created by security/azure_security.sql) sees masked names and rates.

Runs as the Entra admin locally, or as the CI identity (role southbank_etl) in GitHub
Actions: both are exempt from RLS for the unfiltered counts, and both may impersonate
dashboard_app and mask_probe.

Run after `dbt build --target azure`. Usage (repo root, venv active, `az login` done):
    python scripts/check_security.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dashboard"))

import azure_warehouse  # noqa: E402  (dashboard/azure_warehouse.py)
from load_to_azure import connect as connect_admin  # noqa: E402

LOCATIONS = ["Melbourne", "Brisbane", "Amazon FBA"]
LOCATION_MARTS = ["dim_location", "fct_sales", "fct_channel_fees", "rpt_pnl_lines",
                  "rpt_reconciliation_xero"]
FINANCE_ONLY_MARTS = ["dim_employee", "fct_labour_shifts", "rpt_reconciliation_payroll"]
REFERENCE_MARTS = ["dim_date", "dim_product", "dim_account"]
PROTECTED = LOCATION_MARTS + FINANCE_ONLY_MARTS

failures: list[str] = []


def check(ok: bool, message: str) -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {message}")
    if not ok:
        failures.append(message)


def scalar(connection, sql: str, params: tuple = ()):
    _, rows = azure_warehouse.query(connection, sql, params)
    return rows[0][0]


def counts(connection, tables: list[str]) -> dict[str, int]:
    return {t: scalar(connection, f"SELECT COUNT(*) FROM analytics.{t}") for t in tables}


def locations_in(connection, table: str) -> set[str]:
    _, rows = azure_warehouse.query(connection, f"SELECT DISTINCT location FROM analytics.{table}")
    return {row[0] for row in rows}


def close_quietly(connection) -> None:
    try:
        connection.close()
    except Exception:
        pass  # the server may already have ended the session


def denied(connection, sql: str) -> bool:
    try:
        azure_warehouse.query(connection, sql)
    except Exception as error:  # permission errors surface as driver exceptions
        return "permission was denied" in str(error).lower()
    return False


def main() -> int:
    print("Connecting as the signed-in identity (unfiltered counts, policies, masking) ...")
    admin = connect_admin()
    try:
        cursor = admin.cursor()

        print("\n1. Row-level security policies")
        cursor.execute("""
            SELECT OBJECT_NAME(sp.target_object_id), p.is_enabled, sp.predicate_definition
            FROM sys.security_policies p
            JOIN sys.security_predicates sp ON sp.object_id = p.object_id
            WHERE p.schema_id = SCHEMA_ID('security')
              AND OBJECT_SCHEMA_NAME(sp.target_object_id) = 'analytics'""")
        policies = {row[0]: (row[1], row[2]) for row in cursor.fetchall()}
        for table in PROTECTED:
            expected = "fn_finance_only" if table in FINANCE_ONLY_MARTS else "fn_location_access"
            enabled, definition = policies.get(table, (False, ""))
            check(bool(enabled) and expected in definition,
                  f"{table}: policy enabled, uses {expected}")
        unexpected = sorted(set(policies) - set(PROTECTED))
        check(not unexpected, f"no policies on other tables {unexpected or ''}".strip())

        cursor.execute("SELECT " + ", ".join(
            f"(SELECT COUNT(*) FROM analytics.{t})" for t in PROTECTED + REFERENCE_MARTS))
        full = dict(zip(PROTECTED + REFERENCE_MARTS, cursor.fetchone()))

        print("\n8. Dynamic data masking on raw.employees (as mask_probe)")
        cursor.execute("EXECUTE AS USER = 'mask_probe';")
        try:
            cursor.execute("SELECT full_name, hourly_rate FROM raw.employees")
            masked = cursor.fetchall()
        finally:
            cursor.execute("REVERT;")
        admin.rollback()  # nothing was written; this just ends the implicit transaction
        check(len(masked) > 0 and all(r[0].endswith("XXXX") and len(r[0]) == 5 for r in masked),
              f"full_name masked ({len(masked)} rows, e.g. {masked[0][0] if masked else '-'})")
        # raw columns are NVARCHAR (loaded as text), so default() masks them as 'xxxx'.
        check(len(masked) > 0 and all(r[1] == "xxxx" for r in masked),
              f"hourly_rate masked (e.g. {masked[0][1] if masked else '-'})")
        cursor.close()
    finally:
        admin.close()

    print("\n2. Melbourne manager (role=manager, allowed_locations=Melbourne)")
    con = azure_warehouse.connect_reader("manager", ["Melbourne"])
    try:
        for table in LOCATION_MARTS:
            found = locations_in(con, table)
            check(found == {"Melbourne"}, f"{table}: locations {sorted(found)}")
        for table, n in counts(con, FINANCE_ONLY_MARTS).items():
            check(n == 0, f"{table}: {n} rows (finance only)")
        for table, n in counts(con, REFERENCE_MARTS).items():
            check(n == full[table], f"{table}: {n} of {full[table]} rows (reference data)")

        print("\n6. dashboard_reader cannot read raw data or staging views")
        check(denied(con, "SELECT TOP 1 * FROM raw.employees"), "raw.employees: permission denied")
        check(denied(con, "SELECT TOP 1 * FROM analytics_staging.stg_employees"),
              "analytics_staging.stg_employees: permission denied")

        print("\n7. Session context is read-only")
        try:
            azure_warehouse.query(
                con, "EXEC sp_set_session_context @key = N'role', @value = N'finance'; SELECT 1")
            refusal = ""
        except Exception as error:
            refusal = str(error)
        # SQL Server refuses because the key was set with @read_only = 1 (and may then end
        # the session, which is why the close below is allowed to fail).
        check(any(word in refusal.lower() for word in ("read_only", "read-only", "readonly")),
              "changing role to 'finance' is refused: "
              + (refusal.split("[SQL Server]")[-1].strip()[:90] if refusal else "NOT refused"))
    finally:
        close_quietly(con)

    print("\n3. No session context")
    con = azure_warehouse.connect_reader(None, None)
    try:
        for table, n in counts(con, PROTECTED).items():
            check(n == 0, f"{table}: {n} rows")
        for table, n in counts(con, REFERENCE_MARTS).items():
            check(n == full[table], f"{table}: {n} of {full[table]} rows (reference data)")
    finally:
        con.close()

    print("\n4. Finance (role=finance)")
    con = azure_warehouse.connect_reader("finance", LOCATIONS)
    try:
        for table, n in counts(con, PROTECTED + REFERENCE_MARTS).items():
            check(n == full[table] and n > 0, f"{table}: {n} of {full[table]} rows")
    finally:
        con.close()

    print()
    if failures:
        print(f"FAILED: {len(failures)} check(s).", file=sys.stderr)
        return 1
    print("All security checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
