from unittest.mock import MagicMock

import pytest
from psycopg.errors import QueryCanceled

from mcp_postgres_analyst import database


def test_timeout_is_not_reported_as_connection_failure(monkeypatch):
    monkeypatch.setenv("READONLY_DATABASE_URL", "postgresql://unused")
    monkeypatch.setattr(database.psycopg, "connect", MagicMock())

    with pytest.raises(QueryCanceled):
        with database.readonly_connection():
            raise QueryCanceled("statement timeout")
