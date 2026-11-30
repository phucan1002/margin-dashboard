"""Load the raw CSV exports into Azure SQL Database, schema raw, as text.

Every CSV in data/raw/ and data/client_records/ is loaded into raw.<file name> (e.g.
data/raw/amazon_settlement.csv -> raw.amazon_settlement). All columns are NVARCHAR(400)
with the CSV's own column names (including hyphenated ones such as [posted-date]), so
types are cast by the dbt staging models exactly as on DuckDB. Empty fields are loaded as
NULL, which is how DuckDB's read_csv(all_varchar=true) reads them.

Re-runnable: each table is truncated and reloaded in one transaction. Fails (and leaves
that table unchanged) if a value is longer than 400 characters, if an existing table's
columns do not match the CSV header, or if the loaded row count differs from the file.

Sign-in uses Microsoft Entra ID via ActiveDirectoryDefault (azure-identity's
DefaultAzureCredential), which picks up your Azure CLI login. Sign in once first:
    az login --tenant $env:AZURE_TENANT_ID --allow-no-subscriptions
No user name or password is used or stored. See docs/DECISIONS.md (correction 10) for
why ActiveDirectoryInteractive and ActiveDirectoryDeviceCode are not used.

Usage (repo root, venv active):
    python scripts/load_to_azure.py
"""

from __future__ import annotations

import csv
import sys
import time
from pathlib import Path

import mssql_python

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIRS = [ROOT / "data" / "raw", ROOT / "data" / "client_records"]
SERVER = "sql-southbank-phucan.database.windows.net"
DATABASE = "southbank"
SCHEMA = "raw"
MAX_LEN = 400
BATCH_SIZE = 1000
CONNECT_ATTEMPTS = 3


class LoadError(RuntimeError):
    pass


def quote(identifier: str) -> str:
    """Quote a SQL Server identifier: [name], with ] doubled."""
    return "[" + identifier.replace("]", "]]") + "]"


def connect() -> mssql_python.Connection:
    parts = [
        f"Server=tcp:{SERVER},1433",
        f"Database={DATABASE}",
        "Authentication=ActiveDirectoryDefault",  # uses the Azure CLI login (az login)
        "Encrypt=yes",
        "TrustServerCertificate=no",
    ]
    connection_string = ";".join(parts) + ";"

    for attempt in range(1, CONNECT_ATTEMPTS + 1):
        try:
            # timeout= is the login timeout (mssql_python rejects "Connection Timeout" in
            # the connection string). 60 s: the serverless database can take ~1 minute
            # to resume. dbt's login_timeout in profiles.yml is passed the same way.
            return mssql_python.connect(connection_string, autocommit=False, timeout=60)
        except mssql_python.Error as error:
            # 40613: "Database ... is not currently available" while it resumes.
            waking = "40613" in str(error) or "not currently available" in str(error)
            if not waking or attempt == CONNECT_ATTEMPTS:
                raise
            print(f"Database is resuming (attempt {attempt}/{CONNECT_ATTEMPTS}); retrying in 20 s ...")
            time.sleep(20)
    raise AssertionError("unreachable")


def read_csv(path: Path) -> tuple[list[str], list[list[str | None]]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        rows = []
        for line_no, record in enumerate(reader, start=2):
            if len(record) != len(header):
                raise LoadError(f"{path.name} line {line_no}: {len(record)} fields, header has {len(header)}")
            for column, value in zip(header, record):
                if len(value) > MAX_LEN:
                    raise LoadError(
                        f"{path.name} line {line_no}, column {column}: {len(value)} characters "
                        f"(limit {MAX_LEN})")
            rows.append([value if value != "" else None for value in record])
    return header, rows


def existing_columns(cursor, table: str) -> list[str] | None:
    cursor.execute(
        "SELECT c.name FROM sys.columns c "
        "JOIN sys.tables t ON t.object_id = c.object_id "
        "JOIN sys.schemas s ON s.schema_id = t.schema_id "
        "WHERE s.name = ? AND t.name = ? ORDER BY c.column_id",
        (SCHEMA, table))
    names = [row[0] for row in cursor.fetchall()]
    return names or None


def load_table(connection, path: Path) -> tuple[str, int, int]:
    table = path.stem
    target = f"{quote(SCHEMA)}.{quote(table)}"
    header, rows = read_csv(path)
    cursor = connection.cursor()
    try:
        columns = existing_columns(cursor, table)
        if columns is None:
            column_sql = ", ".join(f"{quote(name)} NVARCHAR({MAX_LEN}) NULL" for name in header)
            cursor.execute(f"CREATE TABLE {target} ({column_sql})")
        elif columns != header:
            raise LoadError(
                f"{target} exists with columns {columns}, but {path.name} has {header}. "
                f"Drop the table to recreate it.")

        cursor.execute(f"TRUNCATE TABLE {target}")
        insert = (f"INSERT INTO {target} ({', '.join(quote(name) for name in header)}) "
                  f"VALUES ({', '.join('?' for _ in header)})")
        for start in range(0, len(rows), BATCH_SIZE):
            cursor.executemany(insert, rows[start:start + BATCH_SIZE])

        cursor.execute(f"SELECT COUNT(*) FROM {target}")
        loaded = cursor.fetchone()[0]
        if loaded != len(rows):
            raise LoadError(f"{target}: loaded {loaded} rows, file has {len(rows)}")
        connection.commit()
        return table, len(rows), loaded
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()


def main() -> int:
    files = sorted(path for folder in SOURCE_DIRS for path in folder.glob("*.csv"))
    if not files:
        print("No CSV files found.", file=sys.stderr)
        return 1

    # Print each line as it is written, so the device-code instructions appear at once
    # even when output is piped or redirected (Python buffers piped stdout otherwise).
    sys.stdout.reconfigure(line_buffering=True)
    print(f"Connecting to {SERVER} / {DATABASE} with your Azure CLI login ...")
    connection = connect()
    print("Signed in and connected.")
    try:
        cursor = connection.cursor()
        cursor.execute(
            f"IF SCHEMA_ID(N'{SCHEMA}') IS NULL EXEC(N'CREATE SCHEMA {quote(SCHEMA)}')")
        connection.commit()
        cursor.close()

        results = []
        for path in files:
            table, file_rows, loaded = load_table(connection, path)
            results.append((table, file_rows, loaded))
            print(f"  {SCHEMA}.{table:<30} {loaded:>7,} rows")
    except LoadError as error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 1
    finally:
        connection.close()

    print(f"Loaded {len(results)} tables, {sum(r[2] for r in results):,} rows in total; "
          f"every table's row count matches its file.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
