"""고정 가상 사례의 수동 품질 검수를 준비한다. --live 없이는 모델을 호출하지 않는다."""

import argparse
import copy
import hashlib
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from boso_ai.chat_context import prepare_chat_context
from boso_ai.chatbot import answer_policy_question
from boso_ai.llm_client import GeminiClient, LLMError, LLMSettings
from boso_ai.policy_context import prepare_policy_context
from boso_ai.summary import summarize_policy
from boso_ai.todos import extract_policy_todos

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


def load_cases():
    return json.loads((FIXTURES / "ai_evaluation.json").read_text(encoding="utf-8"))


def case_input(case):
    """고정 사례를 기존 가상 스냅샷·서버 payload에 적용한다."""
    filename = (
        "chat_context.example.json" if case["task"] == "chat" else ("policy_context.example.json")
    )
    payload = json.loads((FIXTURES / filename).read_text(encoding="utf-8"))
    if case["task"] == "chat":
        payload["question"] = case["question"]
        payload["policies"][0].update(copy.deepcopy(case.get("policy", {})))
        prepare_chat_context(payload)
    else:
        payload["policy"].update(copy.deepcopy(case["policy"]))
        if case["previous"] is None:
            payload["previous"] = None
        else:
            payload["previous"].update(copy.deepcopy(case["previous"]))
        prepare_policy_context(**payload, allow_examples=True)
    return payload


def observations(task, result):
    """문장의 정규식 채점 없이 구조화된 필드만 대조한다."""
    if task == "summary":
        return {
            "needs_review": result.needs_review,
            "comparison_missing": result.change_summary is None,
        }
    if task == "todos":
        return {
            "needs_review": result.needs_review,
            "action_count": len(result.actions),
            "transport_cards": sorted(result.eligibility.transport_cards),
            "due_dates": [action.due_date for action in result.actions],
            "requires_confirmation": result.eligibility.requires_confirmation,
        }
    return {"needs_more_info": result.needs_more_info}


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description="가상 AI 평가 사례·수동 검수 기록 준비")
    parser.add_argument("--live", action="store_true", help="유료 모델 요청을 명시적으로 허용")
    parser.add_argument(
        "--case", action="append", dest="case_ids", help="실행할 사례 ID, 반복 가능"
    )
    parser.add_argument("--output", type=Path, help="검수용 JSON 저장 위치, 기본은 stdout")
    args = parser.parse_args(argv)
    cases = load_cases()
    known = {case["id"] for case in cases}
    if args.case_ids and not set(args.case_ids) <= known:
        parser.error("존재하지 않는 사례 ID입니다.")
    if args.case_ids:
        cases = [case for case in cases if case["id"] in args.case_ids]
    # 입력 사례 검증은 설정을 읽거나 실제 모델을 호출하기 전에 끝낸다.
    inputs = [(case, case_input(case)) for case in cases]
    report = {
        "mode": "live" if args.live else "dry_run",
        "created_at": datetime.now(UTC).isoformat(),
        "data_kind": "synthetic_only",
        "manual_review": "pending",
        "input_sha256": {
            name: hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest()
            for name in (
                "ai_evaluation.json",
                "policy_context.example.json",
                "chat_context.example.json",
            )
        },
        "cases": [],
    }
    client = None
    if args.live:
        try:
            settings = replace(LLMSettings.from_env(), max_attempts=1)
            client = GeminiClient(settings)
            report["model"] = settings.model
        except LLMError as error:
            print(error.code, file=sys.stderr)
            return 1
    failed = False
    for case, payload in inputs:
        entry = {
            "id": case["id"],
            "task": case["task"],
            "status": "not_run",
            "expected": case["expected"],
            "manual_checks": case["review"],
            "manual_review": "pending",
        }
        if client is not None:
            try:
                if case["task"] == "chat":
                    result = answer_policy_question(client=client, payload=payload)
                elif case["task"] == "summary":
                    result = summarize_policy(client=client, **payload, allow_examples=True)
                else:
                    result = extract_policy_todos(client=client, **payload, allow_examples=True)
                actual = observations(case["task"], result)
                checks = {key: actual[key] == value for key, value in case["expected"].items()}
                entry.update(
                    status="generated",
                    result=result.model_dump(mode="json"),
                    automatic_checks=checks,
                )
                failed |= not all(checks.values())
            except LLMError as error:
                entry.update(status="error", code=error.code, attempts=error.attempts)
                failed = True
        report["cases"].append(entry)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
