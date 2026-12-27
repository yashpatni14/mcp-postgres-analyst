"""Pipeline mode: the model only writes SQL; code runs it through MCP."""

from pydantic import BaseModel
from langchain_ollama import ChatOllama

from run_agent import extract_mcp_result, extract_model_call_metrics


class SQLAnswer(BaseModel):
    sql: str


PIPELINE_PROMPT = """Write one PostgreSQL SELECT query that answers the question.
Use only the tables and columns listed. Prefix tables with their schema.
Join tables to show names instead of IDs. Use GROUP BY with aggregates.

Join example from an unrelated library database:
SELECT w.writer_name, COUNT(*) AS book_count
FROM library.books AS b
JOIN library.writers AS w ON w.writer_id = b.writer_id
GROUP BY w.writer_name
ORDER BY book_count DESC
LIMIT 3
"""


async def run_pipeline(question, model_name, num_ctx, run_select, schema_context):
    """Ask for SQL, run it, and retry once with the database error."""
    model = ChatOllama(
        model=model_name, temperature=0, num_ctx=num_ctx
    ).with_structured_output(SQLAnswer, method="json_schema", include_raw=True)

    messages = [
        ("system", PIPELINE_PROMPT + schema_context),
        ("user", question),
    ]
    outcome = {"model_calls": [], "tool_calls": [], "tool_results": [], "result": None}

    for _ in range(2):
        reply = await model.ainvoke(messages)
        outcome["model_calls"].append(extract_model_call_metrics(reply["raw"]))
        answer = reply["parsed"]

        if answer is None:
            error = "The reply was not valid JSON with an sql field."
        else:
            outcome["tool_calls"].append(
                {"name": "run_select", "arguments": {"sql": answer.sql}, "phase": "agent"}
            )
            try:
                content = await run_select.ainvoke({"sql": answer.sql})
                parsed = extract_mcp_result(content)
            except Exception as exc:
                content, parsed = str(exc), None

            ok = parsed is not None and "rows" in parsed
            outcome["tool_results"].append({
                "name": "run_select",
                "status": "success" if ok else "error",
                "content": content,
                "parsed_result": parsed,
            })
            if ok:
                outcome["result"] = parsed
                break
            error = (
                " ".join(block.get("text", "") for block in content)
                if isinstance(content, list) else str(content)
            )

        messages += [
            ("assistant", answer.sql if answer else ""),
            ("user", f"That failed: {error[:400]}\nReturn a corrected query."),
        ]

    return outcome
