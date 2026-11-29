"""저장된 모든 실제 호출을 포함하고 같은 18건의 전후 지표를 계산한다. 네트워크 없음."""

import json
import runpy
from collections import Counter
from pathlib import Path

from boso_ai.collected_validation import pointer

HERE = Path(__file__).resolve().parent
aggregate = runpy.run_path(str(HERE.parents[1] / "scripts/evaluate_policy_quality.py"))["aggregate"]


def load(name):
    data = json.loads((HERE / name).read_text(encoding="utf-8"))
    assert data["metrics"]["complete"], name
    return data


def measure(reports):
    entries = [entry for report in reports for entry in report["entries"]]
    result = aggregate(entries, len(entries))
    stages = [stage for entry in entries for stage in entry["stages"]]
    target_ok = 0
    for stage in stages:
        raw = stage["raw"]
        if not isinstance(raw, dict) or not stage["inspection"]["schema_pass"]:
            continue
        try:
            for evidence in raw["evidence"]:
                assert evidence["targets"]
                assert len(evidence["targets"]) == len(set(evidence["targets"]))
                for path in evidence["targets"]:
                    pointer(raw["data"], path)
            target_ok += 1
        except (ValueError, AssertionError):
            pass
    result["resolvable_target_tasks"] = target_ok
    result["resolvable_target_rate"] = target_ok / len(stages) if stages else None
    groups = {
        "target_and_benefit_criteria": {
            "age_min",
            "age_max",
            "regions",
            "benefits_contains",
            "benefits_null",
        },
        "action_criteria": {"action_kinds", "no_actions", "all_due_null", "all_urls_null"},
    }
    for name, keys in groups.items():
        values = [
            value
            for entry in entries
            for key, value in entry["usable_expectations"].items()
            if key in keys
        ]
        result[name] = {
            "passed": sum(values),
            "total": len(values),
            "rate": sum(values) / len(values),
        }
    return result


before = [load("before-30s.json"), load("before-real-30s.json")]
after = [load("final-synthetic.json"), load("final-real.json")]
assert [entry["case_id"] for report in before for entry in report["entries"]] == [
    entry["case_id"] for report in after for entry in report["entries"]
]
assert before[0]["dataset_sha256"] == after[0]["dataset_sha256"]
assert before[1]["dataset_sha256"] == after[1]["dataset_sha256"]
assert all(report["settings"] == before[0]["settings"] for report in [*before, *after])
all_runs = {}
http = Counter()
finishes = Counter()
for path in sorted(HERE.glob("*.json")):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict) or not value.get("live") or "entries" not in value:
        continue
    assert value["metrics"]["complete"], path.name
    all_runs[path.name] = value["metrics"]
    for entry in value["entries"]:
        for stage in entry["stages"]:
            for request in stage["requests"]:
                http[str(request["status"])] += 1
                finishes.update(request["finish_reasons"])
comparison = {
    "cohort": "same synthetic 12 + real raw 6; one analysis per case; all failures included",
    "before": measure(before),
    "after": measure(after),
    "synthetic_before": measure(before[:1]),
    "synthetic_after": measure(after[:1]),
    "real_before": measure(before[1:]),
    "real_after": measure(after[1:]),
    "all_runs": all_runs,
    "all_runs_http_status": dict(http),
    "all_runs_finish_reasons": dict(finishes),
    "total_recorded_requests": sum(item["api_requests"] for item in all_runs.values()),
    "manual_semantic_accuracy": "See REVIEW.md; expectations are not full semantic accuracy.",
}
(HERE / "comparison.json").write_text(
    json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
print(
    json.dumps(
        {key: comparison[key] for key in ("before", "after", "total_recorded_requests")},
        ensure_ascii=False,
    )
)
