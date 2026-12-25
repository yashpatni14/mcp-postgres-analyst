import argparse
import asyncio
import json
import time
from pathlib import Path

from langchain.agents import create_agent
from langchain_ollama import ChatOllama
from langchain_mcp_adapters.client import MultiServerMCPClient

from run_agent import SYSTEM_PROMPT, extract_mcp_result


CASES_PATH = Path("eval/evaluation_cases.json")


def save_record(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


def load_completed(path):
    if not path.exists():
        return set()

    completed = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            record = json.loads(line)
            if not str(record.get("error") or "").startswith("ConnectError:"):
                completed.add((record["case_id"], record["run"]))
    return completed


async def evaluate_case(case, run_number, model_name):
    started = time.perf_counter()

    record = {
        "case_id": case["id"],
        "category": case["category"],
        "run": run_number,
        "question": case["question"],
        "model": model_name,
        "tool_calls": [],
        "tool_results": [],
        "answer": None,
        "usage": {},
        "error": None,
    }

    try:
        client = MultiServerMCPClient({
            "music_db": {
                "transport": "streamable_http",
                "url": "http://127.0.0.1:8000/mcp",
            }
        })

        tools = await client.get_tools()
        tool_map = {tool.name: tool for tool in tools}

        # Inspect all four approved schemas before each evaluation run.
        tables_result = await tool_map["list_tables"].ainvoke({})

        table_names = [
            "music.artists",
            "music.albums",
            "music.tracks",
            "music.youtube_videos",
        ]

        schemas = {}

        record["tool_calls"].append({
            "name": "list_tables",
            "arguments": {},
            "phase": "preflight",
        })

        for table_name in table_names:
            schema = await tool_map["describe_table"].ainvoke(
                {"table": table_name}
            )
            schemas[table_name] = schema

            record["tool_calls"].append({
                "name": "describe_table",
                "arguments": {"table": table_name},
                "phase": "preflight",
            })

        schema_context = (
            "\n\nVERIFIED DATABASE INFORMATION (obtained directly from MCP):\n"
            + json.dumps(
                {
                    "available_tables": tables_result,
                    "schemas": schemas,
                },
                default=str,
            )
        )
        model = ChatOllama(model=model_name, temperature=0)

        agent = create_agent(
            model=model,
            tools=tools,
            system_prompt=SYSTEM_PROMPT + schema_context,
        )

        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": case["question"]}]},
            config={"recursion_limit": 25},
        )

        messages = result["messages"]

        for message in messages:
            if type(message).__name__ == "AIMessage":
                for call in getattr(message, "tool_calls", []):
                    record["tool_calls"].append({
                        "name": call.get("name"),
                        "arguments": call.get("args", {}),
                        "phase": "agent",
                    })

                usage = getattr(message, "usage_metadata", None)
                if usage:
                    for key in ("input_tokens", "output_tokens", "total_tokens"):
                        record["usage"][key] = (
                            record["usage"].get(key, 0) + usage.get(key, 0)
                        )

            elif type(message).__name__ == "ToolMessage":
                content = message.content
                parsed = extract_mcp_result(content)

                record["tool_results"].append({
                    "name": message.name,
                    "status": getattr(message, "status", "unknown"),
                    "content": content,
                    "parsed_result": parsed,
                })

        record["answer"] = messages[-1].content if messages else None

    except Exception as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"

    record["elapsed_seconds"] = round(time.perf_counter() - started, 3)
    record["tool_call_count"] = len(record["tool_calls"])

    return record


async def main():
    parser = argparse.ArgumentParser(
        description="Resumable evaluation runner for the read-only MCP analyst."
    )
    parser.add_argument("--model", default="qwen2.5:1.5b")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--output", default="eval/baseline_runs.jsonl")
    parser.add_argument("--case-id")
    parser.add_argument("--category")
    args = parser.parse_args()

    if args.runs < 1:
        parser.error("--runs must be at least 1.")

    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))

    if args.case_id:
        cases = [case for case in cases if case["id"] == args.case_id]

    if args.category:
        cases = [
            case for case in cases
            if case["category"] == args.category
        ]

    if not cases:
        parser.error("No evaluation cases match those filters.")

    output_path = Path(args.output)
    completed = load_completed(output_path)

    total = len(cases) * args.runs
    skipped = 0
    executed = 0

    print(f"Cases selected: {len(cases)}")
    print(f"Runs per case: {args.runs}")
    print(f"Model: {args.model}")
    print(f"Output: {output_path}")
    print("Existing completed runs will be skipped.")
    print()

    for case in cases:
        for run_number in range(1, args.runs + 1):
            key = (case["id"], run_number)

            if key in completed:
                skipped += 1
                print(f"Skipping {case['id']} run {run_number}: already saved")
                continue

            print(
                f"[{executed + skipped + 1}/{total}] "
                f'{case["id"]} run {run_number}: {case["question"]}'
            )

            record = await evaluate_case(
                case, run_number, args.model
            )

            save_record(output_path, record)
            completed.add(key)
            executed += 1

            print(
                f'  Saved | {record["elapsed_seconds"]:.2f}s | '
                f'tool calls: {record["tool_call_count"]} | '
                f'error: {record["error"] or "none"}'
            )

    print("\nEvaluation batch finished.")
    print("New runs saved:", executed)
    print("Existing runs skipped:", skipped)
    print("Output file:", output_path)


if __name__ == "__main__":
    asyncio.run(main())
