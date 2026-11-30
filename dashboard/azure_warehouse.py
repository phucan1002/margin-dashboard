"""Azure SQL connections for dashboard readers (used by dashboard/app.py when
WAREHOUSE=azure, and by scripts/check_security.py, so the check tests this exact code).

connect_reader(role, locations) returns a connection that:
  1. signs in with Microsoft Entra ID via ActiveDirectoryDefault (your Azure CLI login;
     in production the app's own managed identity) - no user name or password;
  2. drops to the low-privilege database user dashboard_app (role dashboard_reader:
     SELECT on schema analytics only) with EXECUTE AS ... WITH NO REVERT, so the session
     can never return to the signed-in identity's rights (the Entra admin is db_owner,
     which row-level security exempts);
  3. sets SESSION_CONTEXT role and allowed_locations with @read_only = 1, so no later
     statement in the session can change them. The row-level security predicates
     (security/azure_security.sql) read these two keys.

Open one connection per query and close it (do not enable mssql_python pooling here: an
impersonated, read-only-context session must never be handed to another user).
"""

from __future__ import annotations

import time

import mssql_python

SERVER = "sql-southbank-phucan.database.windows.net"
DATABASE = "southbank"
READER_USER = "dashboard_app"
CONNECT_ATTEMPTS = 3

CONNECTION_STRING = (
    f"Server=tcp:{SERVER},1433;Database={DATABASE};"
    "Authentication=ActiveDirectoryDefault;Encrypt=yes;TrustServerCertificate=no;"
)


def _connect() -> mssql_python.Connection:
    # mssql_python enables connection pooling automatically unless told otherwise. A pooled
    # close() would try to reset and reuse this session, which must never happen to an
    # impersonated (WITH NO REVERT) session with read-only context: the reset fails and
    # the server ends the session, and a successful reuse would leak one user's context to
    # the next. So pooling is switched off: close() really closes.
    mssql_python.pooling(enabled=False)
    for attempt in range(1, CONNECT_ATTEMPTS + 1):
        try:
            # timeout= is the login timeout; the serverless database can take ~1 minute to resume.
            return mssql_python.connect(CONNECTION_STRING, autocommit=True, timeout=60)
        except mssql_python.Error as error:
            waking = "40613" in str(error) or "not currently available" in str(error)
            if not waking or attempt == CONNECT_ATTEMPTS:
                raise
            time.sleep(20)
    raise AssertionError("unreachable")


def connect_reader(role: str | None, locations: list[str] | None) -> mssql_python.Connection:
    """Connection as dashboard_app with read-only session context. Pass None to set no
    context at all (used by check_security.py to prove that no context means no rows)."""
    connection = _connect()
    try:
        cursor = connection.cursor()
        cursor.execute(f"EXECUTE AS USER = N'{READER_USER}' WITH NO REVERT;")
        if role is not None:
            cursor.execute(
                "EXEC sp_set_session_context @key = N'role', @value = ?, @read_only = 1;",
                (role,))
        if locations is not None:
            cursor.execute(
                "EXEC sp_set_session_context @key = N'allowed_locations', @value = ?, @read_only = 1;",
                (",".join(locations),))
        cursor.close()
    except Exception:
        connection.close()
        raise
    return connection


def query(connection: mssql_python.Connection, sql: str, params: tuple = ()) -> tuple[list[str], list[tuple]]:
    """Run one query; return (column names, rows as tuples)."""
    cursor = connection.cursor()
    try:
        cursor.execute(sql, params) if params else cursor.execute(sql)
        columns = [column[0] for column in cursor.description]
        return columns, [tuple(row) for row in cursor.fetchall()]
    finally:
        cursor.close()
