"""Compare the dbt output on the two targets: local DuckDB (dev) and Azure SQL (azure).

Runs the same summary queries on both and prints every difference larger than 0.01:
  1. P&L by month x location from rpt_pnl_lines: revenue, COGS, channel fees, labour and
     contribution margin (revenue - COGS - channel fees - labour).
  2. Row counts of every mart model.
  3. Reconciliation status counts (Xero and payroll).
A key present on only one side also counts as a difference. Exits 1 if anything differs.

Run after `dbt build` on both targets. Azure sign-in as in load_to_azure.py (Azure CLI
login + ActiveDirectoryDefault).

Usage (repo root, venv active):
    python scripts/compare_targets.py
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

import duckdb

from load_to_azure import connect as connect_azure

ROOT = Path(__file__).resolve().parents[1]
DUCKDB_PATH = ROOT / "data" / "warehouse.duckdb"
SCHEMAS = {"duckdb": "main", "azure": "analytics"}
TOLERANCE = Decimal("0.01")

MARTS = [
    "dim_account", "dim_date", "dim_employee", "dim_location", "dim_product",
    "fct_channel_fees", "fct_labour_shifts", "fct_sales",
    "rpt_pnl_lines", "rpt_reconciliation_payroll", "rpt_reconciliation_xero",
]

# Portable SQL (runs unchanged on DuckDB and T-SQL); {schema} is the only substitution.
# Each query returns key columns first, then numeric value columns.
QUERIES = {
    "P&L by month x location": (2, """
        select month, location, revenue, cogs, channel_fees, labour,
               revenue - cogs - channel_fees - labour as contribution
        from (
            select month, location,
                   sum(case when account_class = 'Revenue'      then amount else 0 end) as revenue,
                   sum(case when account_class = 'COGS'         then amount else 0 end) as cogs,
                   sum(case when account_class = 'Channel fees' then amount else 0 end) as channel_fees,
                   sum(case when account_class = 'Labour'       then amount else 0 end) as labour
            from {schema}.rpt_pnl_lines
            group by month, location
        ) as by_location
    """),
    "Mart row counts": (1, "\n        union all\n".join(
        f"select '{name}' as model, count(*) as row_count from {{schema}}.{name}" for name in MARTS)),
    "Reconciliation status counts": (2, """
        select 'xero' as reconciliation, status, count(*) as line_count
        from {schema}.rpt_reconciliation_xero group by status
        union all
        select 'payroll', status, count(*)
        from {schema}.rpt_reconciliation_payroll group by status
    """),
}


def fetch(cursor, sql: str, key_count: int) -> tuple[list[str], dict[tuple, list[Decimal]]]:
    cursor.execute(sql)
    names = [column[0] for column in cursor.description][key_count:]
    rows = {}
    for row in cursor.fetchall():
        key = tuple(str(value).strip() for value in row[:key_count])
        rows[key] = [Decimal(str(value)) if value is not None else None for value in row[key_count:]]
    return names, rows


def compare(title: str, names: list[str], left: dict, right: dict) -> list[str]:
    problems = []
    for key in sorted(set(left) | set(right)):
        label = " | ".join(key)
        if key not in left or key not in right:
            side = "DuckDB" if key not in left else "Azure SQL"
            problems.append(f"{title}: [{label}] missing on {side}")
            continue
        for name, a, b in zip(names, left[key], right[key]):
            if a is None or b is None or abs(a - b) > TOLERANCE:
                problems.append(f"{title}: [{label}] {name}: DuckDB {a} vs Azure SQL {b}")
    return problems


def main() -> int:
    results = {}
    duck = duckdb.connect(str(DUCKDB_PATH), read_only=True)
    try:
        for title, (keys, sql) in QUERIES.items():
            results[(title, "duckdb")] = fetch(duck.cursor(), sql.format(schema=SCHEMAS["duckdb"]), keys)
    finally:
        duck.close()

    print("Connecting to Azure SQL with your Azure CLI login ...")
    azure = connect_azure()
    try:
        for title, (keys, sql) in QUERIES.items():
            cursor = azure.cursor()
            results[(title, "azure")] = fetch(cursor, sql.format(schema=SCHEMAS["azure"]), keys)
            cursor.close()
    finally:
        azure.close()

    problems = []
    for title in QUERIES:
        names, left = results[(title, "duckdb")]
        _, right = results[(title, "azure")]
        found = compare(title, names, left, right)
        problems += found
        values = sum(len(v) for v in left.values())
        print(f"{title:<30} {len(left):>3} rows, {values:>3} values: "
              f"{'OK' if not found else f'{len(found)} DIFFERENCES'}")

    if problems:
        print(f"\n{len(problems)} difference(s) larger than {TOLERANCE}:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    print(f"\nDuckDB and Azure SQL agree on every value (tolerance {TOLERANCE}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
