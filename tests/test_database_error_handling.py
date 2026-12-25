import pytest
from mcp.server.fastmcp.exceptions import ToolError
from psycopg.errors import QueryCanceled

from mcp_postgres_analyst.tools import _friendly_database_error


def test_statement_timeout_returns_specific_error():
    exc = QueryCanceled(
        "canceling statement due to statement timeout"
    )

    result = _friendly_database_error(exc)

    assert isinstance(result, ToolError)
    assert "five-second database timeout" in str(result).lower()
    assert "cannot connect" not in str(result).lower()
