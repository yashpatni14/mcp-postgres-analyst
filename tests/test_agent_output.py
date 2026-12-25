import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from run_agent import extract_mcp_result, print_exact_rows


def test_extract_mcp_result():
    content = [
        {
            "type": "text",
            "text": '{"columns":["track_name"],"rows":[["Blinding Lights"]],"returned":1}',
        }
    ]

    result = extract_mcp_result(content)

    assert result["columns"] == ["track_name"]
    assert result["rows"] == [["Blinding Lights"]]
    assert result["returned"] == 1


def test_extract_mcp_result_rejects_invalid_content():
    assert extract_mcp_result("not JSON") is None
    assert extract_mcp_result(None) is None


def test_print_exact_rows(capsys):
    result = {
        "columns": ["track_name", "spotify_streams"],
        "rows": [["Blinding Lights", 3386520288]],
        "returned": 1,
        "truncated": False,
    }

    print_exact_rows(result)
    output = capsys.readouterr().out

    assert "Blinding Lights" in output
    assert "3,386,520,288" in output
    assert "Rows returned: 1" in output
    assert "Truncated: False" in output
