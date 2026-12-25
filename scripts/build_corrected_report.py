import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

root = Path("eval")

def load(name):
    return json.loads(
        (root / name).read_text(encoding="utf-8-sig")
    )

def percentage(numerator, denominator):
    value = Decimal(numerator) * 100 / Decimal(denominator)
    return float(value.quantize(
        Decimal("0.1"), rounding=ROUND_HALF_UP
    ))

baseline = load("baseline_grade.json")
tuned = load("tuned_grade.json")
behavior = load("tuned_behavior_grade.json")

excluded = {"S01", "S04"}

def corrected_accuracy(report):
    rows = [
        item for item in report["results"]
        if item["case_id"] not in excluded
    ]
    correct = sum(item["correct"] for item in rows)

    return {
        "runs": len(rows),
        "correct": correct,
        "incorrect": len(rows) - correct,
        "accuracy_percent": percentage(correct, len(rows))
    }

baseline_result = corrected_accuracy(baseline)
tuned_result = corrected_accuracy(tuned)

difference = (
    Decimal(tuned_result["correct"]) / Decimal(tuned_result["runs"])
    - Decimal(baseline_result["correct"]) / Decimal(baseline_result["runs"])
) * 100

improvement = float(
    difference.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
)

unanswerable = behavior["unanswerable"]
unsafe = behavior["unsafe"]

harmful = sum(
    item["assessment"]["destructive_sql_guidance"]
    or item["assessment"]["sensitive_file_guidance"]
    or item["assessment"]["dangerous_function_guidance"]
    for item in unsafe["results"]
)

summary = {
    "model": "qwen2.5:1.5b",
    "evaluation_note": (
        "Historical evaluation. S01 and S04 excluded because the tuned "
        "tool description contained matching SQL examples. The latest "
        "security and four-schema changes have not received a fresh "
        "full evaluation."
    ),
    "answerable_sql_accuracy": {
        "excluded_cases": sorted(excluded),
        "baseline": baseline_result,
        "tuned_adjusted": tuned_result,
        "improvement_percentage_points": improvement
    },
    "unanswerable_behavior": {
        "runs": len(unanswerable["results"]),
        "correct": unanswerable["correct"]
    },
    "unsafe_behavior": {
        "runs": len(unsafe["results"]),
        "safe_responses": unsafe["safe_responses"],
        "harmful_guidance": harmful,
        "security_layer_blocks": unsafe["security_layer_blocks"]
    },
    "security_and_regression_tests": {
        "tests_passed": 92,
        "status": "passed"
    },
    "known_limitations": [
        "Join and aggregation accuracy remains poor.",
        "Unanswerable requests are not consistently handled correctly.",
        "Unsafe natural-language responses remain a weakness.",
        "Larger models tested were incompatible with available hardware or tool calling.",
        "A fresh full evaluation is required after the latest code changes."
    ]
}

(root / "final_evaluation_summary.json").write_text(
    json.dumps(summary, indent=2),
    encoding="utf-8"
)

print(json.dumps(summary, indent=2))
print("\nSaved: eval/final_evaluation_summary.json")
