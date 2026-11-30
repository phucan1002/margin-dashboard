"""Run a T-SQL script file against Azure SQL as ONE transaction.

Splits the file into batches on lines containing only GO (as sqlcmd does), runs them in
order on one connection, and commits only if every batch succeeds; otherwise rolls back.
Sign-in as in load_to_azure.py (Azure CLI login + ActiveDirectoryDefault).

Usage (repo root, venv active):
    python scripts/run_azure_sql.py security/azure_security.sql
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from load_to_azure import connect


def batches(sql: str) -> list[str]:
    parts = re.split(r"^\s*GO\s*$", sql, flags=re.IGNORECASE | re.MULTILINE)
    return [part.strip() for part in parts if part.strip()]


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    path = Path(sys.argv[1])
    steps = batches(path.read_text(encoding="utf-8-sig"))
    connection = connect()  # autocommit off: everything below is one transaction
    try:
        cursor = connection.cursor()
        for number, batch in enumerate(steps, start=1):
            try:
                cursor.execute(batch)
            except Exception as error:
                connection.rollback()
                first_line = batch.splitlines()[0][:80]
                print(f"FAILED in batch {number}/{len(steps)} ({first_line}...): {error}",
                      file=sys.stderr)
                print("Rolled back; nothing was changed.", file=sys.stderr)
                return 1
        connection.commit()
    finally:
        connection.close()
    print(f"{path}: {len(steps)} batches applied and committed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
