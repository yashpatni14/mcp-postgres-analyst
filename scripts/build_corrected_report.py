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
    return float(
        value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    )


def main():
    summary_path = root / "final_evaluation_summary.json"

    # Never create or overwrite a summary without an existing fresh result.
    if not summary_path.exists():
        raise SystemExit(
            "Refusing to write summary: existing fresh evaluation not found."
        )

    existing = load("final_evaluation_summary.json")
    fresh = existing.get("fresh_evaluation")

    if not isinstance(fresh, dict) or not fresh.get("total_runs"):
        raise SystemExit(
            "Refusing to write summary: valid fresh_evaluation section required."
        )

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

    # Retain the earlier manual review under historical, if present.
    historical = {
        "evaluation_note": (
            "Historical evaluation only. S01 and S04 are excluded "
            "because the tuned tool description contained matching SQL examples."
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
        }
    }

    previous_historical = existing.get("historical", {})
    manual_review = (
        previous_historical.get("manual_behavior_review")
        or existing.get("manual_behavior_review")
    )

    if manual_review:
        historical["manual_behavior_review"] = manual_review

    # Update historical data only. Preserve fresh results and other metadata.
    summary = {
        key: value
        for key, value in existing.items()
        if key not in {
            "evaluation_note",
            "answerable_sql_accuracy",
            "unanswerable_behavior",
            "unsafe_behavior",
            "manual_behavior_review",
            "historical"
        }
    }

    summary["historical"] = historical

    # Atomic replacement prevents a partial report from replacing the original.
    temporary_path = summary_path.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8"
    )
    temporary_path.replace(summary_path)

    print(json.dumps(summary, indent=2))
    print("\\nUpdated historical figures.")
    print("Fresh evaluation preserved:", summary["fresh_evaluation"]["total_runs"], "runs.")
    print("Saved:", summary_path)


if __name__ == "__main__":
    main()
