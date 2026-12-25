"""Additional hostile SQL cases for the read-only validator."""

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from mcp_postgres_analyst.sql_security import validate_readonly_sql


@pytest.mark.parametrize(
    "query",
    [
        "SELECT pg_try_advisory_lock(1)",
        "SELECT pg_try_advisory_lock_shared(1)",
        "SELECT pg_try_advisory_xact_lock(1)",
        "SELECT pg_try_advisory_xact_lock_shared(1)",
        "SELECT pg_stat_file('/etc/passwd')",
        "SELECT pg_ls_dir('/')",
        "SELECT pg_ls_tmpdir()",
        "SELECT pg_ls_logdir()",
        "SELECT pg_ls_waldir()",
        "SELECT pg_ls_archive_statusdir()",
        "SELECT pg_log_backend_memory_contexts(1)",
        "SELECT * FROM music.tracks FOR UPDATE",
        "SELECT * FROM music.tracks FOR SHARE",
    ],
)
def test_rejects_additional_hostile_queries(query: str) -> None:
    with pytest.raises(ToolError):
        validate_readonly_sql(query)
