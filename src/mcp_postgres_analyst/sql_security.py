"""SQLGlot validation for the read-only PostgreSQL query tool."""

from __future__ import annotations

from sqlglot import exp, parse
from sqlglot.errors import ParseError
from mcp.server.fastmcp.exceptions import ToolError


ALLOWED_SCHEMA = "music"
ALLOWED_TABLES = {
    "artists",
    "albums",
    "tracks",
    "youtube_videos",
}

# These operations must never be accepted, even when nested in a CTE
# or subquery. PostgreSQL permissions remain the final security boundary.
BLOCKED_NODE_TYPES = {
    "Alter",
    "Attach",
    "Command",
    "Commit",
    "Copy",
    "Create",
    "Delete",
    "Detach",
    "Drop",
    "Grant",
    "Insert",
    "Into",
    "Lock",
    "Merge",
    "Pragma",
    "Revoke",
    "Rollback",
    "Set",
    "Transaction",
    "TruncateTable",
    "Update",
    "Use",
}

BLOCKED_FUNCTIONS = {
    "format",
    "pad",
    "repeat",
    "dblink",
    "dblink_connect",
    "dblink_connect_u",
    "lo_export",
    "lo_import",
    "nextval",
    "pg_advisory_lock",
    "pg_advisory_lock_shared",
    "pg_advisory_xact_lock",
    "pg_try_advisory_lock",
    "pg_try_advisory_lock_shared",
    "pg_try_advisory_xact_lock",
    "pg_try_advisory_xact_lock_shared",
    "pg_cancel_backend",
    "pg_terminate_backend",
    "pg_reload_conf",
    "pg_rotate_logfile",
    "pg_read_binary_file",
    "pg_read_file",
    "pg_ls_dir",
    "pg_ls_tmpdir",
    "pg_ls_logdir",
    "pg_ls_waldir",
    "pg_ls_archive_statusdir",
    "pg_stat_file",
    "pg_log_backend_memory_contexts",
    "pg_sleep",
    "pg_sleep_for",
    "pg_sleep_until",
    "pg_notify",
    "set_config",
    "setval",
}


def _node_type(node: exp.Expression) -> str:
    """Return the SQLGlot expression class name."""
    return node.__class__.__name__


def _function_name(node: exp.Expression) -> str | None:
    """Get the normalized SQL function name, not an argument value."""
    if not isinstance(node, exp.Func):
        return None

    try:
        sql_name = node.sql_name()
        if sql_name:
            return str(sql_name).lower()
    except (AttributeError, ValueError):
        pass

    name = getattr(node, "name", None)
    if name:
        return str(name).lower()

    return None


def validate_readonly_sql(sql_text: str) -> None:
    """Accept one SELECT query over approved music tables, or raise ToolError."""

    if not isinstance(sql_text, str) or not sql_text.strip():
        raise ToolError("sql must contain a query.")

    try:
        statements = parse(sql_text, read="postgres")
    except ParseError:
        raise ToolError(
            "SQL could not be parsed. Submit one valid PostgreSQL SELECT query."
        ) from None

    # SQLGlot may return None entries for empty statements, such as trailing
    # semicolons. Ignore those, but reject multiple actual statements.
    statements = [statement for statement in statements if statement is not None]

    if len(statements) != 1:
        raise ToolError("Only one SQL statement is allowed.")

    statement = statements[0]

    # SELECT, UNION, INTERSECT, and EXCEPT are read-query roots.
    allowed_roots = (exp.Select, exp.Union, exp.Intersect, exp.Except)
    if not isinstance(statement, allowed_roots):
        raise ToolError("Only read-only SELECT queries are allowed.")

    # CTE names are allowed as references, but their underlying table
    # references are still checked below.
    cte_names = {
        cte.alias_or_name.lower()
        for cte in statement.find_all(exp.CTE)
        if cte.alias_or_name
    }

    for node in statement.walk():
        node_type = _node_type(node)

        if node_type in BLOCKED_NODE_TYPES:
            raise ToolError(
                "The query contains a prohibited SQL operation."
            )

        # Functions SQLGlot does not recognise (query_to_xml, current_setting,
        # pg_get_viewdef and so on) are refused by default.
        if isinstance(node, exp.Anonymous):
            raise ToolError("The query uses a prohibited database function.")

        # Every pg_catalog relation starts with pg_, so a CTE must not be able
        # to vouch for such a name in another scope.
        if isinstance(node, exp.Table) and node.name.lower().startswith("pg_"):
            raise ToolError(
                "The query may reference only approved music tables, "
                "not system catalogs."
            )

        function_name = _function_name(node)
        if function_name in BLOCKED_FUNCTIONS:
            raise ToolError(
                "The query uses a prohibited database function."
            )

        if isinstance(node, exp.Table):
            table_name = node.name.lower()
            schema_name = node.db.lower() if node.db else ""
            catalog_name = node.catalog.lower() if node.catalog else ""

            # A CTE reference is not a physical database table.
            if not schema_name and not catalog_name and table_name in cte_names:
                continue

            if (
                catalog_name
                or schema_name != ALLOWED_SCHEMA
                or table_name not in ALLOWED_TABLES
            ):
                raise ToolError(
                    "The query may reference only approved music tables: "
                    "music.artists, music.albums, music.tracks, "
                    "music.youtube_videos."
                )
