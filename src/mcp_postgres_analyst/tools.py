"""Typed service functions backing the four read-only MCP tools."""

from __future__ import annotations

import json
import logging
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time as datetime_time
from decimal import Decimal
from typing import Any, Iterator
from uuid import UUID

import psycopg
from mcp.server.fastmcp.exceptions import ToolError
from psycopg import errors, sql
from psycopg.rows import dict_row

from .database import readonly_connection
from .sql_security import validate_readonly_sql

SCHEMA_NAME = "music"
MAX_SAMPLE_LIMIT = 10
MAX_SELECT_LIMIT = 200
DEFAULT_SELECT_LIMIT = 100
MAX_RESPONSE_BYTES = 1_000_000
MAX_SQL_CHARACTERS = 50_000

TABLES: dict[str, str] = {
    "artists": "Distinct artist strings from the source dataset.",
    "albums": "Album titles associated with their source artist.",
    "tracks": "Track metadata, Spotify audio features, stream counts, and listening platform.",
    "youtube_videos": "YouTube video observations and engagement metadata linked to tracks.",
}

_audit_logger = logging.getLogger("mcp_postgres_analyst.audit")
if not _audit_logger.handlers:
    _handler = logging.StreamHandler(sys.stderr)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _audit_logger.addHandler(_handler)
    _audit_logger.setLevel(logging.INFO)
    _audit_logger.propagate = False


@dataclass
class AuditState:
    row_count: int = 0
    outcome: str = "allowed"


@contextmanager
def _audit_call(tool_name: str, arguments: dict[str, Any]) -> Iterator[AuditState]:
    """Emit one JSON-line audit record for every tool call, without secrets."""

    state = AuditState()
    started = time.perf_counter()
    try:
        yield state
    except Exception:
        state.outcome = "blocked"
        raise
    finally:
        record = {
            "time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "tool": tool_name,
            "arguments": arguments,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "row_count": state.row_count,
            "outcome": state.outcome,
        }
        _audit_logger.info(json.dumps(record, ensure_ascii=False, default=str))


def _friendly_database_error(exc: psycopg.Error) -> ToolError:
    """Map database exceptions to brief messages without SQL, DSNs, or traces."""

    state = getattr(exc, "sqlstate", None)
    if state == "57014":
        return ToolError(
            "The query exceeded the five-second database timeout. Narrow the query and try again."
        )
    if state in {"42601", "42702", "42703", "42803", "42883", "42P01"}:
        primary = getattr(getattr(exc, "diag", None), "message_primary", None)
        detail = f" PostgreSQL: {primary[:200]}" if primary else ""
        return ToolError(
            "The SQL could not be run. Check its syntax and verify table and column names with describe_table."
            + detail
        )
    if state == "42501":
        return ToolError(
            "PostgreSQL denied this operation. Use only data the music_reader role is permitted to read."
        )
    return ToolError(
        "The database request failed. Check PostgreSQL status, the requested table or column names, and reader permissions."
    )


def _validate_table(table: str) -> str:
    """Resolve a table against the fixed allow-list; callers never supply SQL identifiers."""

    candidate = table.strip()
    if candidate.startswith(f"{SCHEMA_NAME}."):
        candidate = candidate[len(SCHEMA_NAME) + 1 :]
    if candidate not in TABLES:
        allowed = ", ".join(TABLES)
        raise ToolError(f"Unknown table '{candidate}'. Choose one of: {allowed}.")
    return candidate


def _json_value(value: Any) -> Any:
    """Convert PostgreSQL/Python values to MCP JSON-compatible values."""

    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Decimal):
        # Keep decimal precision exact instead of coercing to a binary float.
        return str(value)
    if isinstance(value, (datetime, date, datetime_time)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return str(value)


def _serialized_size(columns: list[str], rows: list[list[Any]]) -> int:
    payload = {"columns": columns, "rows": rows, "truncated": False}
    return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _fit_rows(
    columns: list[str], raw_rows: list[tuple[Any, ...]], requested_limit: int
) -> tuple[list[list[Any]], bool]:
    """Apply both the caller row limit and the one-megabyte response budget."""

    rows: list[list[Any]] = []
    truncated = len(raw_rows) > requested_limit

    for raw_row in raw_rows[:requested_limit]:
        candidate = [_json_value(value) for value in raw_row]
        if _serialized_size(columns, [*rows, candidate]) > MAX_RESPONSE_BYTES:
            truncated = True
            break
        rows.append(candidate)

    return rows, truncated


def list_tables() -> dict[str, Any]:
    """List the four allow-listed project tables with descriptions and approximate row counts."""

    with _audit_call("list_tables", {}) as audit:
        query = """
            SELECT
                c.relname AS table_name,
                COALESCE(obj_description(c.oid, 'pg_class'), '') AS description,
                GREATEST(c.reltuples, 0)::bigint AS approximate_rows
            FROM pg_class AS c
            JOIN pg_namespace AS n ON n.oid = c.relnamespace
            WHERE n.nspname = %s
              AND c.relkind IN ('r', 'p')
              AND c.relname = ANY(%s)
            ORDER BY c.relname
        """
        try:
            with readonly_connection() as connection:
                with connection.cursor(row_factory=dict_row) as cursor:
                    cursor.execute(query, (SCHEMA_NAME, list(TABLES)))
                    rows = cursor.fetchall()
        except ToolError:
            raise
        except psycopg.Error as exc:
            raise _friendly_database_error(exc) from None

        tables = [
            {
                "table": f"{SCHEMA_NAME}.{row['table_name']}",
                "description": row["description"] or TABLES[row["table_name"]],
                "approximate_rows": int(row["approximate_rows"]),
            }
            for row in rows
        ]
        audit.row_count = len(tables)
        return {"tables": tables}


def describe_table(table: str) -> dict[str, Any]:
    """Describe columns and primary, unique, and foreign keys for an allow-listed table."""

    with _audit_call("describe_table", {"table": table}) as audit:
        table_name = _validate_table(table)
        columns_query = """
            SELECT column_name, data_type, is_nullable, ordinal_position
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            ORDER BY ordinal_position
        """
        keys_query = """
            SELECT
                con.conname AS constraint_name,
                CASE con.contype
                    WHEN 'p' THEN 'PRIMARY KEY'
                    WHEN 'u' THEN 'UNIQUE'
                    WHEN 'f' THEN 'FOREIGN KEY'
                END AS constraint_type,
                array_agg(att.attname ORDER BY key_cols.ordinality) AS columns,
                ref_ns.nspname AS referenced_schema,
                ref_table.relname AS referenced_table,
                array_agg(ref_att.attname ORDER BY key_cols.ordinality)
                    FILTER (WHERE ref_att.attname IS NOT NULL) AS referenced_columns
            FROM pg_constraint AS con
            JOIN pg_class AS tbl ON tbl.oid = con.conrelid
            JOIN pg_namespace AS tbl_ns ON tbl_ns.oid = tbl.relnamespace
            JOIN LATERAL unnest(con.conkey) WITH ORDINALITY
                AS key_cols(attnum, ordinality) ON TRUE
            JOIN pg_attribute AS att
              ON att.attrelid = tbl.oid AND att.attnum = key_cols.attnum
            LEFT JOIN pg_class AS ref_table ON ref_table.oid = con.confrelid
            LEFT JOIN pg_namespace AS ref_ns ON ref_ns.oid = ref_table.relnamespace
            LEFT JOIN LATERAL unnest(con.confkey) WITH ORDINALITY
                AS ref_keys(attnum, ordinality)
              ON ref_keys.ordinality = key_cols.ordinality
            LEFT JOIN pg_attribute AS ref_att
              ON ref_att.attrelid = ref_table.oid AND ref_att.attnum = ref_keys.attnum
            WHERE tbl_ns.nspname = %s
              AND tbl.relname = %s
              AND con.contype IN ('p', 'u', 'f')
            GROUP BY con.oid, con.conname, con.contype,
                     ref_ns.nspname, ref_table.relname
            ORDER BY con.conname
        """
        try:
            with readonly_connection() as connection:
                with connection.cursor(row_factory=dict_row) as cursor:
                    cursor.execute(columns_query, (SCHEMA_NAME, table_name))
                    columns = cursor.fetchall()
                    cursor.execute(keys_query, (SCHEMA_NAME, table_name))
                    key_rows = cursor.fetchall()
        except ToolError:
            raise
        except psycopg.Error as exc:
            raise _friendly_database_error(exc) from None

        if not columns:
            raise ToolError(
                f"Table '{SCHEMA_NAME}.{table_name}' was not found. Check that the schema is initialized."
            )

        grouped: list[dict[str, Any]] = []
        for row in key_rows:
            key: dict[str, Any] = {
                "name": row["constraint_name"],
                "type": row["constraint_type"],
                "columns": list(row["columns"] or []),
            }
            if row["constraint_type"] == "FOREIGN KEY":
                key["references"] = {
                    "table": f"{row['referenced_schema']}.{row['referenced_table']}",
                    "columns": list(row["referenced_columns"] or []),
                }
            grouped.append(key)

        output_columns = [
            {
                "name": row["column_name"],
                "type": row["data_type"],
                "nullable": row["is_nullable"] == "YES",
                "position": int(row["ordinal_position"]),
            }
            for row in columns
        ]
        audit.row_count = len(output_columns)
        return {
            "table": f"{SCHEMA_NAME}.{table_name}",
            "description": TABLES[table_name],
            "columns": output_columns,
            "keys": grouped,
        }


def sample_rows(table: str, limit: int = 5) -> dict[str, Any]:
    """Return up to ten example rows from an allow-listed project table."""

    with _audit_call("sample_rows", {"table": table, "limit": limit}) as audit:
        table_name = _validate_table(table)
        if not 1 <= limit <= MAX_SAMPLE_LIMIT:
            raise ToolError(f"limit must be between 1 and {MAX_SAMPLE_LIMIT}.")

        query = sql.SQL("SELECT * FROM {}.{} LIMIT %s").format(
            sql.Identifier(SCHEMA_NAME), sql.Identifier(table_name)
        )
        try:
            with readonly_connection() as connection:
                with connection.cursor(row_factory=dict_row) as cursor:
                    cursor.execute(query, (limit + 1,))
                    raw_rows = cursor.fetchall()
        except ToolError:
            raise
        except psycopg.Error as exc:
            raise _friendly_database_error(exc) from None

        columns = list(raw_rows[0].keys()) if raw_rows else []
        row_dicts: list[dict[str, Any]] = []
        truncated = len(raw_rows) > limit
        for raw in raw_rows[:limit]:
            candidate = {key: _json_value(value) for key, value in raw.items()}
            encoded = json.dumps(
                {"columns": columns, "rows": [*row_dicts, candidate]},
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            if len(encoded) > MAX_RESPONSE_BYTES:
                truncated = True
                break
            row_dicts.append(candidate)

        audit.row_count = len(row_dicts)
        return {
            "table": f"{SCHEMA_NAME}.{table_name}",
            "columns": columns,
            "rows": row_dicts,
            "returned": len(row_dicts),
            "truncated": truncated,
        }


def run_select(sql_text: str, limit: int = DEFAULT_SELECT_LIMIT) -> dict[str, Any]:
    """Execute a row-returning query in a read-only transaction and cap its response."""

    with _audit_call("run_select", {"sql": sql_text, "limit": limit}) as audit:
        if not sql_text or not sql_text.strip():
            raise ToolError("sql must contain a query.")
        if len(sql_text) > MAX_SQL_CHARACTERS:
            raise ToolError(f"sql must be {MAX_SQL_CHARACTERS} characters or fewer.")
        if not 1 <= limit <= MAX_SELECT_LIMIT:
            raise ToolError(f"limit must be between 1 and {MAX_SELECT_LIMIT}.")

        # Reject unsafe SQL before opening a database connection.
        validate_readonly_sql(sql_text)

        try:
            with readonly_connection() as connection:
                # A named cursor fetches only the requested number of rows from
                # the server instead of buffering the entire result in Python.
                with connection.cursor(name="mcp_select_result") as cursor:
                    cursor.execute(sql_text)
                    if cursor.description is None:
                        raise ToolError(
                            "The SQL did not return rows. Use a SELECT query that produces a result set."
                        )
                    columns = [description.name for description in cursor.description]
                    raw_rows = cursor.fetchmany(limit + 1)
        except ToolError:
            raise
        except psycopg.Error as exc:
            raise _friendly_database_error(exc) from None

        rows, truncated = _fit_rows(columns, raw_rows, limit)
        audit.row_count = len(rows)
        return {
            "columns": columns,
            "rows": rows,
            "returned": len(rows),
            "truncated": truncated,
            "max_rows": limit,
            "max_response_bytes": MAX_RESPONSE_BYTES,
        }
