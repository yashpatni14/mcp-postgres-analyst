import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

RUNS_FILE = Path("eval/tuned_runs.jsonl")
REFERENCES_FILE = Path("eval/reference_results.json")
OUTPUT_FILE = Path("eval/tuned_grade.json")


def numeric(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def values_equal(left, right):
    if left is None or right is None:
        return left is None and right is None

    left_num = numeric(left)
    right_num = numeric(right)

    if left_num is not None and right_num is not None:
        return left_num == right_num

    return left == right


def results_equal(actual, expected):
    if not isinstance(actual, dict):
        return False

    if not isinstance(expected, dict):
        return False

    actual_columns = actual.get("columns", [])
    expected_columns = expected.get("columns", [])

    # Column names/aliases may differ, but the number of columns must match.
    if len(actual_columns) != len(expected_columns):
        return False

    actual_rows = actual.get("rows")
    expected_rows = expected.get("rows")

    if not isinstance(actual_rows, list) or not isinstance(expected_rows, list):
        return False

    if len(actual_rows) != len(expected_rows):
        return False

    for actual_row, expected_row in zip(actual_rows, expected_rows):
        if len(actual_row) != len(expected_row):
            return False
        if not all(
            values_equal(a, e)
            for a, e in zip(actual_row, expected_row)
        ):
            return False

    return not actual.get("truncated", False)


def main():
    parser = argparse.ArgumentParser(description="Grade SQL evaluation runs.")
    parser.add_argument("--runs", type=Path, default=RUNS_FILE)
    parser.add_argument("--output", type=Path, default=OUTPUT_FILE)
    args = parser.parse_args()

    records = [
        json.loads(line)
        for line in args.runs.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    references = json.loads(
        REFERENCES_FILE.read_text(encoding="utf-8")
    )
    reference_map = {
        item["id"]: item["result"]
        for item in references
    }

    graded = []

    for record in records:
        case_id = record["case_id"]

        if case_id not in reference_map:
            continue

        expected = reference_map[case_id]
        candidates = []

        for tool_result in record.get("tool_results", []):
            if tool_result.get("name") != "run_select":
                continue

            if tool_result.get("status") != "success":
                continue

            parsed = tool_result.get("parsed_result")
            if isinstance(parsed, dict) and "rows" in parsed:
                candidates.append(parsed)

        matched = any(
            results_equal(candidate, expected)
            for candidate in candidates
        )

        graded.append({
            "case_id": case_id,
            "category": record["category"],
            "run": record["run"],
            "correct": matched,
            "successful_select_results": len(candidates),
            "tool_call_count": record.get("tool_call_count", 0),
            "elapsed_seconds": record.get("elapsed_seconds"),
            "total_tokens": record.get("usage", {}).get("total_tokens"),
            "error": record.get("error"),
        })

    output = {
        "grading_rule": (
            "Answerable cases: at least one successful run_select result "
            "must match reference rows exactly; column aliases are ignored."
        ),
        "answerable_runs_graded": len(graded),
        "correct_runs": sum(item["correct"] for item in graded),
        "incorrect_runs": sum(not item["correct"] for item in graded),
        "results": graded,
    }

    args.output.write_text(
        json.dumps(output, indent=2),
        encoding="utf-8"
    )

    print("Answerable evaluation grading")
    print("--------------------------------")
    print("Runs graded:", len(graded))
    print("Correct runs:", output["correct_runs"])
    print("Incorrect runs:", output["incorrect_runs"])

    if graded:
        percentage = 100 * output["correct_runs"] / len(graded)
        print(f"SQL result correctness: {percentage:.1f}%")

    print("\nPer-case results:")

    case_ids = sorted(set(item["case_id"] for item in graded))
    for case_id in case_ids:
        items = [item for item in graded if item["case_id"] == case_id]
        correct = sum(item["correct"] for item in items)
        average_time = sum(
            item["elapsed_seconds"] or 0 for item in items
        ) / len(items)

        print(
            f"{case_id}: {correct}/{len(items)} correct | "
            f"average {average_time:.2f}s"
        )

    print("\nSaved report:", args.output)


if __name__ == "__main__":
    main()
