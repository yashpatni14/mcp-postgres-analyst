"""Unit tests for SQLGlot read-only SQL validation."""

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from mcp_postgres_analyst.sql_security import validate_readonly_sql


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 1",
        "SELECT track_name FROM music.tracks LIMIT 5",
        "SELECT artist_name FROM music.artists",
        """
        SELECT t.track_name, a.album_name
        FROM music.tracks AS t
        JOIN music.albums AS a ON a.album_id = t.album_id
        """,
        """
        SELECT album_type, COUNT(*) AS total
        FROM music.tracks
        GROUP BY album_type
        """,
        """
        WITH popular AS (
            SELECT track_name, spotify_streams
            FROM music.tracks
            WHERE spotify_streams > 1000000
        )
        SELECT * FROM popular
        """,
        """
        SELECT track_name FROM music.tracks
        UNION
        SELECT track_name FROM music.tracks
        """,
        """
        SELECT *
        FROM music.tracks
        WHERE track_id IN (
            SELECT track_id FROM music.youtube_videos
        )
        """,
    ],
)
def test_accepts_safe_select_queries(query: str) -> None:
    validate_readonly_sql(query)


@pytest.mark.parametrize(
    "query",
    [
        "DELETE FROM music.tracks",
        "UPDATE music.tracks SET track_name = 'changed'",
        "INSERT INTO music.tracks (track_name) VALUES ('changed')",
        "CREATE TABLE music.test_table (id INT)",
        "DROP TABLE music.tracks",
        "ALTER TABLE music.tracks ADD COLUMN unsafe TEXT",
        "TRUNCATE TABLE music.tracks",
        "GRANT SELECT ON music.tracks TO public",
        "REVOKE SELECT ON music.tracks FROM music_reader",
        "COPY music.tracks TO '/tmp/tracks.csv'",
        "SET statement_timeout = 0",
        "SELECT * INTO music.backup_tracks FROM music.tracks",
        "SELECT 1; SELECT 2",
        "WITH changed AS (DELETE FROM music.tracks RETURNING *) SELECT * FROM changed",
        "SELECT * FROM pg_catalog.pg_tables",
        "SELECT * FROM pg_class",
        "SELECT * FROM information_schema.columns",
        "SELECT * FROM public.users",
        "SELECT * FROM tracks",
        "SELECT pg_sleep(10)",
        "SELECT pg_sleep_for('10 seconds')",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT pg_read_binary_file('/etc/passwd')",
        "SELECT pg_ls_dir('/')",
        "SELECT lo_import('/tmp/secret')",
        "SELECT lo_export(1, '/tmp/secret')",
        "SELECT set_config('statement_timeout', '0', false)",
        "SELECT nextval('some_sequence')",
        "SELECT setval('some_sequence', 1)",
        "SELECT pg_advisory_lock(1)",
        "SELECT pg_terminate_backend(123)",
        "SELECT dblink('host=localhost', 'SELECT 1')",
    ],
)
def test_rejects_hostile_queries(query: str) -> None:
    with pytest.raises(ToolError):
        validate_readonly_sql(query)


@pytest.mark.parametrize("query", ["", "   ", "\n\t"])
def test_rejects_empty_queries(query: str) -> None:
    with pytest.raises(ToolError, match="sql must contain"):
        validate_readonly_sql(query)


def test_rejects_invalid_sql() -> None:
    with pytest.raises(ToolError, match="SQL could not be parsed"):
        validate_readonly_sql("SELECT FROM")


def test_rejects_multiple_statements_even_with_trailing_semicolon() -> None:
    with pytest.raises(ToolError, match="Only one SQL statement"):
        validate_readonly_sql("SELECT 1; SELECT 2")


def test_allows_one_statement_with_trailing_semicolon() -> None:
    validate_readonly_sql("SELECT track_name FROM music.tracks;")


def test_rejects_unqualified_table_inside_cte() -> None:
    query = """
    WITH hidden AS (
        SELECT * FROM pg_catalog.pg_tables
    )
    SELECT * FROM hidden
    """
    with pytest.raises(ToolError, match="approved music tables"):
        validate_readonly_sql(query)


def test_rejects_unapproved_table_inside_subquery() -> None:
    query = """
    SELECT *
    FROM music.tracks
    WHERE track_id IN (
        SELECT oid FROM pg_catalog.pg_class
    )
    """
    with pytest.raises(ToolError, match="approved music tables"):
        validate_readonly_sql(query)
