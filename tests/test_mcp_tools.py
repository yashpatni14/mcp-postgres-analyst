"""Integration tests for MCP database-tool service functions.

Run with: uv run --locked --env-file .env --all-groups pytest -q tests/
The tests require a running project PostgreSQL database and music_reader DSN.
"""

from __future__ import annotations

import os

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from mcp_postgres_analyst import tools

pytestmark = pytest.mark.skipif(
    not os.environ.get("READONLY_DATABASE_URL"),
    reason="Set READONLY_DATABASE_URL (for example with uv --env-file .env) to run database integration tests.",
)


def test_list_tables_returns_only_project_tables() -> None:
    result = tools.list_tables()
    names = {item["table"].split(".", 1)[1] for item in result["tables"]}
    assert names == {"artists", "albums", "tracks", "youtube_videos"}
    assert all(item["approximate_rows"] >= 0 for item in result["tables"])


def test_describe_table_returns_columns_and_keys() -> None:
    result = tools.describe_table("tracks")
    columns = {column["name"] for column in result["columns"]}
    assert result["table"] == "music.tracks"
    assert {"track_id", "track_name", "energy_liveness", "spotify_streams"} <= columns
    assert any(key["type"] == "PRIMARY KEY" for key in result["keys"])
    assert any(
        key["type"] == "FOREIGN KEY"
        and key["references"]["table"] == "music.albums"
        for key in result["keys"]
    )


def test_describe_table_accepts_qualified_allowlisted_name() -> None:
    result = tools.describe_table("music.artists")
    assert result["table"] == "music.artists"


def test_sample_rows_respects_limit() -> None:
    result = tools.sample_rows("tracks", limit=5)
    assert result["table"] == "music.tracks"
    assert len(result["rows"]) <= 5
    assert result["returned"] == len(result["rows"])


def test_sample_rows_rejects_unknown_table() -> None:
    with pytest.raises(ToolError, match="Unknown table"):
        tools.sample_rows("pg_catalog.pg_tables")


@pytest.mark.parametrize("limit", [0, 11, -1])
def test_sample_rows_rejects_out_of_range_limit(limit: int) -> None:
    with pytest.raises(ToolError, match="limit must be between"):
        tools.sample_rows("tracks", limit=limit)


def test_run_select_returns_columns_and_rows() -> None:
    result = tools.run_select("SELECT 42 AS answer, 'mcp' AS source", limit=5)
    assert result["columns"] == ["answer", "source"]
    assert result["rows"] == [[42, "mcp"]]
    assert result["truncated"] is False


def test_run_select_marks_truncated_results() -> None:
    result = tools.run_select(
        "SELECT generate_series(1, 5) AS n ORDER BY n", limit=2
    )
    assert result["rows"] == [[1], [2]]
    assert result["returned"] == 2
    assert result["truncated"] is True


@pytest.mark.parametrize("limit", [0, 201, -5])
def test_run_select_rejects_out_of_range_limit(limit: int) -> None:
    with pytest.raises(ToolError, match="limit must be between"):
        tools.run_select("SELECT 1", limit=limit)


def test_run_select_rejects_empty_sql() -> None:
    with pytest.raises(ToolError, match="sql must contain"):
        tools.run_select("   ")


def test_run_select_returns_actionable_error_for_bad_sql() -> None:
    with pytest.raises(ToolError, match="SQL could not be parsed"):
        tools.run_select("SELECT FROM")


def test_run_select_enforces_response_byte_cap(monkeypatch) -> None:
    from contextlib import contextmanager
    from types import SimpleNamespace

    class FakeCursor:
        description = [SimpleNamespace(name="payload")]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql):
            pass

        def fetchmany(self, size):
            return [("x" * 1_100_000,)]

    class FakeConnection:
        def cursor(self, name=None):
            return FakeCursor()

    @contextmanager
    def fake_readonly_connection():
        yield FakeConnection()

    monkeypatch.setattr(
        tools, "readonly_connection", fake_readonly_connection
    )

    # The SELECT itself is harmless. The mocked cursor supplies an
    # oversized result to test response serialization independently.
    result = tools.run_select("SELECT 'payload' AS payload", limit=1)

    assert result["rows"] == []
    assert result["returned"] == 0
    assert result["truncated"] is True
