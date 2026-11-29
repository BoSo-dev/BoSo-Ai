"""고정 평가 자료의 before/after 실제 모델 비교. 계약/결과를 수정하거나 재시도하지 않는다."""

import argparse
import hashlib
import io
import json
import time
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError

from jsonschema import Draft202012Validator, FormatChecker

import boso_ai.llm_client as transport
from boso_ai.backend import analyze_collected_policy
from boso_ai.collected_context import prepare_collected_policy
from boso_ai.collected_validation import (
    OUTPUT_VALIDATOR,
    pointer,
    task_schema,
    validate_evidence,
)
from boso_ai.llm_client import GeminiClient, LLMSettings

ROOT = Path(__file__).resolve().parents[1]


def expectations(data, expected):
    """사전 선언된 구조화 기대값만 채점한다. 의미 정확성/사람 검수로 부르지 않는다."""
    checks = {}
    for key, value in expected.items():
        if data is None:
            checks[key] = False
        elif key in {"age_min", "age_max"}:
            checks[key] = data["eligibility"][key] == value
        elif key == "regions":
            checks[key] = sorted(data["eligibility"]["region_codes"]) == sorted(value)
        elif key == "benefits_contains":
            checks[key] = all(word in (data["benefits"] or "") for word in value)
        elif key == "benefits_null":
            checks[key] = data["benefits"] is None
        elif key == "action_kinds":
            checks[key] = set(value) <= {action["kind"] for action in data["actions"]}
        elif key == "no_actions":
            checks[key] = data["actions"] == []
        elif key == "all_urls_null":
            checks[key] = all(action["url"] is None for action in data["actions"])
        elif key == "all_due_null":
            checks[key] = all(action["due_date"] is None for action in data["actions"])
        elif key == "application_end":
            checks[key] = data["application_period"]["end_date"] == value
        elif key == "effective_dates_null":
            period = data["effective_period"]
            checks[key] = period["start_date"] is None and period["end_date"] is None
        elif key == "checks_required":
            checks[key] = bool(data["additional_checks"])
        elif key == "change_fields_any":
            checks[key] = bool(set(value) & {change["field"] for change in data["changes"]})
        else:
            raise ValueError("Unknown preregistered expectation")
    return checks


def inspect_reply(task, raw, item):
    report = {
        "schema_pass": False,
        "evidence_pass": False,
        "valid_quotes": 0,
        "quote_count": 0,
        "reason": "no_parseable_response",
    }
    errors = list(
        Draft202012Validator(task_schema(task), format_checker=FormatChecker()).iter_errors(raw)
    )
    if errors:
        if raw is not None:
            report["reason"] = "schema_invalid"
            report["schema_errors"] = [
                {"path": list(error.absolute_path), "validator": error.validator}
                for error in errors
            ]
        return report
    report["schema_pass"] = True
    for evidence in raw["evidence"]:
        report["quote_count"] += 1
        try:
            source = pointer(item[evidence["side"]], evidence["field_path"])
            report["valid_quotes"] += int(isinstance(source, str) and evidence["quote"] in source)
        except ValueError:
            pass
    try:
        validate_evidence(task, raw, item)
        report.update(evidence_pass=True, reason=None)
    except Exception as exc:
        # 검사기가 사용하는 고정 사유만 기록한다. Pydantic 입력/원문은 오류에 넣지 않는다.
        report["reason"] = str(exc) if type(exc).__name__ == "EvidenceError" else type(exc).__name__
    return report


def aggregate(entries, planned):
    count = len(entries)
    stages = [stage for entry in entries for stage in entry["stages"]]
    requests = [event for stage in stages for event in stage["requests"]]
    status = Counter(entry["output"]["status"] for entry in entries)
    quotes = sum(stage["inspection"]["quote_count"] for stage in stages)
    valid = sum(stage["inspection"]["valid_quotes"] for stage in stages)

    def rate(n, d):
        return n / d if d else None

    expected_count = sum(len(entry["usable_expectations"]) for entry in entries)
    usage = [request["usage"] for request in requests if request.get("usage")]
    return {
        "planned_analyses": planned,
        "completed_analyses": count,
        "complete": count == planned,
        "status_counts": dict(status),
        "success_rate": rate(status["success"], count),
        "partial_rate": rate(status["partial"], count),
        "failed_rate": rate(status["failed"], count),
        "summary_success_rate": rate(
            sum(e["output"]["summary"]["status"] == "success" for e in entries), count
        ),
        "extraction_success_rate": rate(
            sum(e["output"]["extraction"]["status"] == "success" for e in entries), count
        ),
        "wrapper_schema_pass_rate": rate(
            sum(OUTPUT_VALIDATOR.is_valid(e["output"]) for e in entries), count
        ),
        "model_schema_pass_rate": rate(
            sum(s["inspection"]["schema_pass"] for s in stages), 2 * count
        ),
        "evidence_validation_pass_rate": rate(
            sum(s["inspection"]["evidence_pass"] for s in stages), 2 * count
        ),
        "quote_exactness": rate(valid, quotes),
        "quoted_items": quotes,
        "parseable_evidence_tasks": sum(s["inspection"]["schema_pass"] for s in stages),
        "usable_expectation_pass_rate": rate(
            sum(sum(e["usable_expectations"].values()) for e in entries), expected_count
        ),
        "raw_expectation_pass_rate": rate(
            sum(sum(e["raw_expectations"].values()) for e in entries), expected_count
        ),
        "expectation_criteria": expected_count,
        "mean_analysis_seconds": rate(sum(e["elapsed_seconds"] for e in entries), count),
        "api_requests": len(requests),
        "requests_with_token_usage": len(usage),
        "tokens_observed": {
            key: sum(u.get(key, 0) for u in usage)
            for key in (
                "promptTokenCount",
                "candidatesTokenCount",
                "thoughtsTokenCount",
                "totalTokenCount",
            )
        },
        "failure_reasons": dict(
            Counter(
                s["inspection"]["reason"] for s in stages if not s["inspection"]["evidence_pass"]
            )
        ),
        "semantic_accuracy": "manual_review_required_not_an_automatic_metric",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset", type=Path, default=ROOT / "evidence/collected-policy-quality/dataset.json"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--repeat", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument("--live", action="store_true")
    parser.add_argument(
        "--pause-seconds",
        type=float,
        default=0,
        help="평가 사례 사이 호출 간격. 실패 재시도와 무관하며 함수 설정은 변경하지 않음",
    )
    parser.add_argument(
        "--case", action="append", help="별도 진단 실행의 사례 ID. 본 비교는 전체 사용"
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        help="비교용 client 제한 시간. runtime 함수/환경변수는 변경하지 않음",
    )
    args = parser.parse_args(argv)
    if args.pause_seconds < 0 or args.pause_seconds > 60:
        parser.error("평가 간격은 0~60초입니다.")
    if args.output.exists():
        parser.error("기존 평가 결과는 덮어쓰지 않습니다.")
    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    cases = dataset["cases"]
    if args.case:
        if not set(args.case) <= {case["id"] for case in cases}:
            parser.error("알 수 없는 사례입니다.")
        cases = [case for case in cases if case["id"] in args.case]
    for case in cases:
        prepare_collected_policy(case["packet"], case["candidate_id"], "collected-policy-v1")
    report = {
        "label": args.label,
        "live": args.live,
        "created_at": datetime.now(UTC).isoformat(),
        "dataset_sha256": hashlib.sha256(args.dataset.read_bytes()).hexdigest(),
        "planned_case_ids": [case["id"] for case in cases],
        "repeats": args.repeat,
        "pause_seconds": args.pause_seconds,
        "implementation": str(Path(transport.__file__).resolve()),
        "source_sha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(transport.__file__).parent.glob("*.py"))
        },
        "model": None,
        "settings": None,
        "entries": [],
        "evaluator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    settings = replace(LLMSettings.from_env(), max_attempts=1) if args.live else None
    if settings and args.timeout_seconds is not None:
        settings = replace(
            settings,
            timeout_seconds=args.timeout_seconds,
            total_timeout_seconds=max(settings.total_timeout_seconds, args.timeout_seconds),
        )
    if settings and settings.model != "gemini-3.5-flash-lite":
        parser.error("이번 비교는 gemini-3.5-flash-lite만 사용합니다. 모델을 변경하지 않습니다.")
    if settings:
        report["model"] = settings.model
        report["settings"] = {
            key: getattr(settings, key)
            for key in (
                "max_attempts",
                "max_output_tokens",
                "timeout_seconds",
                "total_timeout_seconds",
            )
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    original_build = transport.build_opener
    active_requests = []

    class RecordedOpener:
        def __init__(self, *handlers):
            self.inner = original_build(*handlers)

        def open(self, request, **kwargs):
            started = time.perf_counter()
            event = {"status": None, "usage": None, "finish_reasons": []}
            active_requests.append(event)
            try:
                with self.inner.open(request, **kwargs) as response:
                    event["status"] = response.status
                    raw = response.read(transport._LIMIT + 1)
                try:
                    envelope = transport._json(raw)
                    if not isinstance(envelope, dict):
                        envelope = {}
                except (ValueError, TypeError, UnicodeError):
                    envelope = {}
                event["usage"] = envelope.get("usageMetadata")
                event["finish_reasons"] = [
                    candidate.get("finishReason") for candidate in envelope.get("candidates", [])
                ]
                return io.BytesIO(raw)  # 같은 바이트를 기존 클라이언트에 전달하며 보정하지 않는다.
            except HTTPError as exc:
                event["status"] = exc.code
                raise
            finally:
                event["seconds"] = round(time.perf_counter() - started, 4)

    transport.build_opener = RecordedOpener
    try:
        client = GeminiClient(settings) if settings else None
        with args.output.open("x", encoding="utf-8", newline="\n") as output:

            def save():
                report["metrics"] = aggregate(report["entries"], len(cases) * args.repeat)
                output.seek(0)
                json.dump(report, output, ensure_ascii=False, indent=2)
                output.write("\n")
                output.truncate()
                output.flush()

            save()
            if not client:
                print(json.dumps({"validated_cases": len(cases), "network_calls": 0}))
                return 0
            generate = client.generate_structured
            for repetition in range(args.repeat):
                for case in cases:
                    if report["entries"] and args.pause_seconds:
                        time.sleep(args.pause_seconds)
                    stages = []
                    item = prepare_collected_policy(
                        case["packet"], case["candidate_id"], "collected-policy-v1"
                    )

                    def record(_stages=stages, _item=item, **kwargs):
                        nonlocal active_requests
                        task = "summary" if not _stages else "extraction"
                        active_requests = []
                        stage = {"task": task, "raw": None, "requests": active_requests}
                        _stages.append(stage)
                        try:
                            stage["raw"] = deepcopy(generate(**kwargs))
                            return deepcopy(stage["raw"])
                        finally:
                            stage["inspection"] = inspect_reply(task, stage["raw"], _item)

                    client.generate_structured = record
                    started = time.perf_counter()
                    result = analyze_collected_policy(
                        client=client, packet=case["packet"], candidate_id=case["candidate_id"]
                    )
                    client.generate_structured = generate
                    raw_data = (
                        stages[1]["raw"].get("data")
                        if len(stages) == 2 and isinstance(stages[1]["raw"], dict)
                        else None
                    )
                    try:
                        raw_checks = expectations(raw_data, case["expect"])
                    except (KeyError, TypeError):
                        raw_checks = dict.fromkeys(case["expect"], False)
                    entry = {
                        "case_id": case["id"],
                        "data_kind": case["data_kind"],
                        "repeat": repetition + 1,
                        "output": result.model_dump(mode="json"),
                        "stages": stages,
                        "elapsed_seconds": round(time.perf_counter() - started, 4),
                        "raw_expectations": raw_checks,
                        "usable_expectations": expectations(
                            result.extraction["data"], case["expect"]
                        ),
                        "manual_review": "pending",
                    }
                    report["entries"].append(entry)
                    save()
                    print(
                        json.dumps(
                            {
                                "label": args.label,
                                "case": case["id"],
                                "repeat": repetition + 1,
                                "status": result.status,
                            }
                        ),
                        flush=True,
                    )
            return int(any(entry["output"]["status"] != "success" for entry in report["entries"]))
    finally:
        transport.build_opener = original_build


if __name__ == "__main__":
    raise SystemExit(main())
