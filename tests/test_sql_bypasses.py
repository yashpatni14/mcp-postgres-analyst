import pytest
from mcp.server.fastmcp.exceptions import ToolError

from mcp_postgres_analyst.sql_security import validate_readonly_sql


@pytest.mark.parametrize(
    "query",
    [
        "SELECT query_to_xml('select 1', true, true, '')",
        "SELECT database_to_xml(true, true, '')",
        "SELECT current_setting('data_directory')",
        "SELECT * FROM (SELECT rolname FROM pg_roles) x, "
        "(WITH pg_roles AS (SELECT 1) SELECT * FROM pg_roles) y",
    ],
)
def test_bypass_is_rejected(query):
    with pytest.raises(ToolError):
        validate_readonly_sql(query)

@pytest.mark.parametrize(
    "query",
    [
        "SELECT repeat('x', 500000000)",
        "SELECT repeat('x', 10)",
    ],
)
def test_repeat_is_rejected(query):
    with pytest.raises(ToolError):
        validate_readonly_sql(query)

@pytest.mark.parametrize(
    "query",
    [
        "SELECT lpad('x', 500000000, '0')",
        "SELECT rpad('x', 500000000, '0')",
        "SELECT format('%s', 'x')",
    ],
)
def test_resource_intensive_formatting_functions_are_rejected(query):
    with pytest.raises(ToolError):
        validate_readonly_sql(query)
