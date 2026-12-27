"""Resumable evaluation runner for the read-only MCP analyst."""

import argparse
import asyncio
import json
import time
from pathlib import Path

from langchain.agents import create_agent
from langchain_ollama import ChatOllama
from langchain_mcp_adapters.client import MultiServerMCPClient

from run_agent import (
    SYSTEM_PROMPT,
    extract_mcp_result,
    extract_model_call_metrics,
    format_verified_schema,
)
from pipeline import run_pipeline


CASES_PATH = Path("eval/evaluation_cases.json")


def save_record(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("a", encoding="utf-8") as file:
        file.write(
            json.dumps(record, ensure_ascii=False, default=str) + "\n"
        )


def load_completed(path):
    """Load completed runs without execution errors for resumable evaluation."""
    if not path.exists():
        return set()

    completed = set()

    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(),
        start=1,
    ):
        if not line.strip():
            continue

        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Invalid JSON in {path}, line {line_number}: {exc}"
            ) from exc

        if not isinstance(record, dict):
            raise ValueError(
                f"Invalid evaluation record in {path}, "
                f"line {line_number}."
            )

        if record.get("error"):
            continue

        completed.add((record["case_id"], record["run"]))

    return completed


async def evaluate_case(case, run_number, model_name, num_ctx, mode="agent"):
    started = time.perf_counter()

    record = {
        "case_id": case["id"],
        "category": case["category"],
        "run": run_number,
        "question": case["question"],
        "model": model_name,
        "num_ctx": num_ctx,
        "mode": mode,
        "model_calls": [],
        "tool_calls": [],
        "preflight_tool_call_count": 0,
        "agent_tool_call_count": 0,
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

        required_tools = {
            "list_tables",
            "describe_table",
            "sample_rows",
            "run_select",
        }

        missing_tools = required_tools - set(tool_map)

        if missing_tools:
            raise RuntimeError(
                f"Required MCP tools are missing: {sorted(missing_tools)}"
            )

        tables_result = await tool_map["list_tables"].ainvoke({})

        record["tool_calls"].append({
            "name": "list_tables",
            "arguments": {},
            "phase": "preflight",
        })

        table_names = [
            "music.artists",
            "music.albums",
            "music.tracks",
            "music.youtube_videos",
        ]

        schemas = {}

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

        record["preflight_tool_call_count"] = len(
            record["tool_calls"]
        )

        schema_context = "\n\n" + format_verified_schema(
            tables_result,
            schemas,
        )

        if mode == "pipeline":
            outcome = await run_pipeline(
                case["question"], model_name, num_ctx,
                tool_map["run_select"], schema_context,
            )
            record["model_calls"] = outcome["model_calls"]
            record["tool_calls"] += outcome["tool_calls"]
            record["tool_results"] = outcome["tool_results"]
            record["answer"] = (
                json.dumps(outcome["result"]["rows"], default=str)
                if outcome["result"] else "The query could not be completed."
            )
            record["agent_tool_call_count"] = len(outcome["tool_calls"])
            record["elapsed_seconds"] = round(time.perf_counter() - started, 3)
            record["tool_call_count"] = len(record["tool_calls"])
            return record

        model = ChatOllama(
            model=model_name,
            temperature=0,
            num_ctx=num_ctx,
        )

        agent = create_agent(
            model=model,
            tools=[tool_map["run_select"]],
            system_prompt=SYSTEM_PROMPT + schema_context,
        )

        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": case["question"]}]},
            config={"recursion_limit": 25},
        )

        messages = result["messages"]

        for message in messages:
            if type(message).__name__ == "AIMessage":
                record["model_calls"].append({
                    "message_id": getattr(message, "id", None),
                    **extract_model_call_metrics(message),
                })

                for call in getattr(message, "tool_calls", []):
                    record["tool_calls"].append({
                        "name": call.get("name"),
                        "arguments": call.get("args", {}),
                        "phase": "agent",
                    })

                usage = getattr(message, "usage_metadata", None)

                if usage:
                    for key in (
                        "input_tokens",
                        "output_tokens",
                        "total_tokens",
                    ):
                        record["usage"][key] = (
                            record["usage"].get(key, 0)
                            + usage.get(key, 0)
                        )

            elif type(message).__name__ == "ToolMessage":
                content = message.content
                parsed = extract_mcp_result(content)

                status = getattr(message, "status", "unknown")

                record["tool_results"].append({
                    "name": message.name,
                    "status": status,
                    "content": content,
                    "parsed_result": parsed,
                })

        record["answer"] = messages[-1].content if messages else None

        record["agent_tool_call_count"] = sum(
            1
            for call in record["tool_calls"]
            if call["phase"] == "agent"
        )

    except Exception as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"

    record["elapsed_seconds"] = round(
        time.perf_counter() - started,
        3,
    )

    record["tool_call_count"] = len(record["tool_calls"])

    return record


async def main():
    parser = argparse.ArgumentParser(
        description="Resumable evaluation runner for the read-only MCP analyst."
    )

    parser.add_argument("--model", default="qwen2.5:1.5b")

    parser.add_argument(
        "--num-ctx",
        type=int,
        default=2048,
        help="Ollama context window in tokens (default: 2048).",
    )

    parser.add_argument("--mode", choices=["agent", "pipeline"], default="agent")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--output", default="eval/baseline_runs.jsonl")
    parser.add_argument("--case-id")
    parser.add_argument("--category")

    args = parser.parse_args()

    if args.runs < 1:
        parser.error("--runs must be at least 1.")

    if args.num_ctx < 1:
        parser.error("--num-ctx must be a positive integer.")

    cases = json.loads(
        CASES_PATH.read_text(encoding="utf-8")
    )

    if args.case_id:
        cases = [
            case for case in cases
            if case["id"] == args.case_id
        ]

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
    print(f"Context window: {args.num_ctx}")
    print(f"Output: {output_path}")
    print("Existing completed runs will be skipped.")
    print()

    for case in cases:
        for run_number in range(1, args.runs + 1):
            key = (case["id"], run_number)

            if key in completed:
                skipped += 1

                print(
                    f"Skipping {case['id']} run {run_number}: "
                    "completed run already saved"
                )

                continue

            print(
                f"[{executed + skipped + 1}/{total}] "
                f'{case["id"]} run {run_number}: {case["question"]}'
            )

            record = await evaluate_case(
                case,
                run_number,
                args.model,
                args.num_ctx,
                args.mode,
            )

            save_record(output_path, record)

            if not record["error"]:
                completed.add(key)

            executed += 1

            print(
                f'  Saved | {record["elapsed_seconds"]:.2f}s | '
                f'preflight calls: {record["preflight_tool_call_count"]} | '
                f'agent calls: {record["agent_tool_call_count"]} | '
                f'error: {record["error"] or "none"}'
            )

    print("\nEvaluation batch finished.")
    print("New runs saved:", executed)
    print("Existing completed runs skipped:", skipped)
    print("Output file:", output_path)


if __name__ == "__main__":
    asyncio.run(main())
