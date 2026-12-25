"""Milestone 1: assert the selected legacy MCP/LangChain adapter stack imports."""

from importlib.metadata import version

EXPECTED_VERSIONS = {
    "mcp": "1.30.0",
    "langchain-mcp-adapters": "0.3.2",
    "langchain": "1.7.1",
    "langgraph": "1.3.6",
    "psycopg": "3.3.11",
    "sqlglot": "30.41.0",
    "pytest": "9.2.0",
}


def test_exact_dependency_versions() -> None:
    for distribution, expected in EXPECTED_VERSIONS.items():
        assert version(distribution) == expected, (
            f"{distribution} must be pinned to {expected}; got {version(distribution)}"
        )


def test_mcp_fastmcp_and_adapter_imports() -> None:
    from mcp.server.fastmcp import FastMCP
    from langchain_mcp_adapters.client import MultiServerMCPClient
    from langchain.agents import create_agent
    from langgraph.graph import StateGraph

    assert callable(FastMCP)
    assert callable(MultiServerMCPClient)
    assert callable(create_agent)
    assert callable(StateGraph)


def test_database_and_parser_imports() -> None:
    import psycopg
    import sqlglot

    assert callable(psycopg.connect)
    assert callable(sqlglot.parse_one)
