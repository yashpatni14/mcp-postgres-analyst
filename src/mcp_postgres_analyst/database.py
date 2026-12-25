"""Database connection helpers for the read-only MCP server."""

from __future__ import annotations

import os
from contextlib import contextmanager
from collections.abc import Iterator

import psycopg
from mcp.server.fastmcp.exceptions import ToolError

CONNECT_TIMEOUT_SECONDS = 5
STATEMENT_TIMEOUT_MS = 5_000
APPLICATION_NAME = "mcp-postgres-analyst"


@contextmanager
def readonly_connection() -> Iterator[psycopg.Connection]:
    """Open a short-lived connection as music_reader in a read-only transaction.

    The DSN is deliberately read only from READONLY_DATABASE_URL. The server
    must never fall back to DATABASE_URL, which belongs to the trusted loader.
    """

    dsn = os.environ.get("READONLY_DATABASE_URL")
    if not dsn:
        raise ToolError(
            "READONLY_DATABASE_URL is not configured. Start the server with the project .env loaded."
        )

    try:
        with psycopg.connect(
            dsn,
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
            application_name=APPLICATION_NAME,
        ) as connection:
            # This is set before any query in the transaction. PostgreSQL role
            # defaults also configure a five-second timeout; this is an extra
            # per-connection safeguard.
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute("SET LOCAL statement_timeout = '5000ms'")
            yield connection
    except psycopg.OperationalError as exc:
        # Do not include the driver message: it can contain host or auth detail.
        sqlstate = getattr(exc, "sqlstate", None)
        if sqlstate == "57014":
            raise  # statement timeout: let the caller report it correctly
        if sqlstate == "28P01":
            raise ToolError(
                "Database authentication failed. Check the music_reader password in READONLY_DATABASE_URL."
            ) from None
        raise ToolError(
            "Cannot connect to PostgreSQL. Check that the database container is healthy and READONLY_DATABASE_URL uses the music_reader account."
        ) from None
