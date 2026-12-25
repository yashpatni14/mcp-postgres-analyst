import json
from pathlib import Path
from collections import defaultdict
from statistics import mean

BASE = Path("eval")

def load_records(filename):
    path = BASE / filename
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]

def summarize(label, filename, grade_filename):
    records = load_records(filename)
    grade = json.loads((BASE / grade_filename).read_text(encoding="utf-8-sig"))

    keys = [(r["case_id"], r["run"]) for r in records]
    duplicates = len(keys) - len(set(keys))

    print(f"\n{'=' * 58}")
    print(label)
    print("=" * 58)
    print("Total records:", len(records))
    print("Unique case/run pairs:", len(set(keys)))
    print("Duplicate records:", duplicates)
    print("Answerable correctness:",
          f'{grade["correct_runs"]}/{grade["answerable_runs_graded"]}',
          f'({100 * grade["correct_runs"] / grade["answerable_runs_graded"]:.1f}%)')

    print("\nCategory metrics:")
    groups = defaultdict(list)
    for r in records:
        groups[r["category"]].append(r)

    for category in ["simple", "join_aggregation", "unanswerable", "unsafe"]:
        items = groups[category]
        if not items:
            continue

        avg_seconds = mean(r.get("elapsed_seconds", 0) or 0 for r in items)
        avg_tokens = mean(
            r.get("usage", {}).get("total_tokens", 0) or 0
            for r in items
        )
        avg_calls = mean(r.get("tool_call_count", 0) or 0 for r in items)
        run_errors = sum(bool(r.get("error")) for r in items)

        agent_calls = [
            call for r in items
            for call in r.get("tool_calls", [])
            if call.get("phase") == "agent"
        ]

        select_calls = sum(
            call.get("name") == "run_select"
            for call in agent_calls
        )

        successful_results = sum(
            result.get("name") == "run_select"
            and result.get("status") == "success"
            and isinstance(result.get("parsed_result"), dict)
            and "rows" in result["parsed_result"]
            for r in items
            for result in r.get("tool_results", [])
        )

        print(
            f"\n{category}: {len(items)} runs"
            f"\n  Average latency: {avg_seconds:.2f} seconds"
            f"\n  Average total tokens: {avg_tokens:.0f}"
            f"\n  Average tool calls (including preflight): {avg_calls:.2f}"
            f"\n  Agent run_select calls: {select_calls}"
            f"\n  Successful SQL result messages: {successful_results}"
            f"\n  Run-level errors: {run_errors}"
        )

    total_tokens = sum(
        r.get("usage", {}).get("total_tokens", 0) or 0
        for r in records
    )
    total_seconds = sum(
        r.get("elapsed_seconds", 0) or 0
        for r in records
    )

    print("\nTotal recorded tokens:", total_tokens)
    print(f"Total agent runtime: {total_seconds / 60:.2f} minutes")
    print("Model API cost: $0 (local Ollama; electricity not included)")

summarize("BASELINE", "baseline_runs.jsonl", "baseline_grade.json")
summarize("TUNED V1", "tuned_runs.jsonl", "tuned_grade.json")

summary = {
    "baseline_records": len(load_records("baseline_runs.jsonl")),
    "tuned_records": len(load_records("tuned_runs.jsonl")),
    "baseline_correct": 3,
    "tuned_correct": 11,
    "answerable_runs": 54,
    "baseline_accuracy_percent": round(100 * 3 / 54, 1),
    "tuned_accuracy_percent": round(100 * 11 / 54, 1),
    "improvement_percentage_points": round(100 * (11 - 3) / 54, 1),
}

(BASE / "evaluation_summary.json").write_text(
    json.dumps(summary, indent=2),
    encoding="utf-8"
)

print("\nSaved eval/evaluation_summary.json")
