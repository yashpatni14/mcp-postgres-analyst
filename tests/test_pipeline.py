import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import pipeline


class FakeModel:
    def __init__(self, *queries):
        self.queries = list(queries)
        self.seen = []

    def with_structured_output(self, *args, **kwargs):
        return self

    async def ainvoke(self, messages):
        self.seen.append(list(messages))
        return {
            "raw": SimpleNamespace(response_metadata={}),
            "parsed": pipeline.SQLAnswer(sql=self.queries.pop(0)),
        }


class FakeTool:
    async def ainvoke(self, arguments):
        if arguments["sql"] == "bad":
            raise RuntimeError('column "x" does not exist')
        return [{"type": "text", "text": json.dumps({"columns": ["n"], "rows": [[1]]})}]


def run(model, monkeypatch):
    monkeypatch.setattr(pipeline, "ChatOllama", lambda **kwargs: model)
    return asyncio.run(pipeline.run_pipeline("q", "m", 2048, FakeTool(), "schema"))


def test_retries_once_with_database_error(monkeypatch):
    model = FakeModel("bad", "good")
    outcome = run(model, monkeypatch)

    assert outcome["result"]["rows"] == [[1]]
    assert "does not exist" in model.seen[1][-1][1]
    assert [r["status"] for r in outcome["tool_results"]] == ["error", "success"]


def test_stops_after_one_retry(monkeypatch):
    outcome = run(FakeModel("bad", "bad"), monkeypatch)

    assert outcome["result"] is None
    assert len(outcome["model_calls"]) == 2
