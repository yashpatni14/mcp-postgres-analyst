"""Integration tests for PostgreSQL-level read-only protection."""

import os

import pytest
from psycopg import errors

from mcp_postgres_analyst.database import readonly_connection


pytestmark = pytest.mark.skipif(
    not os.getenv("READONLY_DATABASE_URL"),
    reason="READONLY_DATABASE_URL is required for database security tests",
)


def test_database_rejects_write_without_sql_validator() -> None:
    """Raw SQL writes must fail even when SQL validation is bypassed."""

    with readonly_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SHOW transaction_read_only")
            assert cursor.fetchone()[0] == "on"

            cursor.execute("SHOW statement_timeout")
            assert cursor.fetchone()[0] == "5s"

            # Deliberately bypass sql_security.py and execute raw SQL.
            # PostgreSQL itself must reject this write.
            with pytest.raises(
                (errors.ReadOnlySqlTransaction, errors.InsufficientPrivilege)
            ):
                cursor.execute(
                    "UPDATE music.tracks "
                    "SET track_name = track_name "
                    "WHERE FALSE"
                )
