import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

import boso_ai.llm_client as llm_module
from boso_ai.llm_client import GeminiClient, LLMSettings
from boso_ai.policy_context import prepare_policy_context

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("ai_evaluation", ROOT / "scripts/evaluate_ai.py")
evaluation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evaluation)
CASES = evaluation.load_cases()


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_fixed_evaluation_input_is_valid_and_case_has_review_criteria(case):
    payload = evaluation.case_input(case)
    assert case["review"]
    assert set(case["expected"]) <= (
        {"needs_review", "comparison_missing"}
        if case["task"] == "summary"
        else {"needs_more_info"}
        if case["task"] == "chat"
        else {
            "needs_review",
            "action_count",
            "transport_cards",
            "due_dates",
            "requires_confirmation",
        }
    )
    if case["task"] != "chat":
        assert payload["policy"]["is_example"] is True


def test_dry_run_needs_no_configuration_and_does_not_claim_quality_pass(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "invalid-model")
    result = subprocess.run(
        [sys.executable, "scripts/evaluate_ai.py"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["mode"] == "dry_run"
    assert report["manual_review"] == "pending"
    assert len(report["cases"]) == len(CASES)
    assert {row["status"] for row in report["cases"]} == {"not_run"}
    assert len({case["id"] for case in CASES}) == len(CASES)


@pytest.mark.parametrize("case", ["valid", "invalid_source", "missing_comparison"])
def test_live_report_distinguishes_generation_errors_and_manual_review(
    monkeypatch,
    tmp_path,
    case,
):
    monkeypatch.setenv("GEMINI_API_KEY", "test-secret")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test")
    requests = []

    class Opener:
        def open(self, request, timeout):
            requests.append(request)
            reply = {
                "summary": "가상 평가 자료입니다. 신청 기한은 명시되지 않았습니다.",
                "change_summary": None,
                "source_keys": ["invented" if case == "invalid_source" else "sample_notice"],
                "needs_review": True,
                "review_reasons": ["첫 버전이며 가상 자료입니다."],
            }
            return io.BytesIO(
                json.dumps(
                    {
                        "candidates": [
                            {
                                "finishReason": "STOP",
                                "content": {"parts": [{"text": json.dumps(reply)}]},
                            }
                        ]
                    }
                ).encode()
            )

    monkeypatch.setattr(llm_module, "build_opener", lambda *args: Opener())
    destination = tmp_path / "report.json"
    case_id = (
        "summary-change-and-deadline"
        if case == "missing_comparison"
        else "summary-first-version-no-deadline"
    )
    exit_code = evaluation.main(
        [
            "--live",
            "--case",
            case_id,
            "--output",
            str(destination),
        ]
    )
    report = json.loads(destination.read_text(encoding="utf-8"))
    assert exit_code == int(case != "valid")
    assert len(requests) == 1
    assert report["manual_review"] == "pending"
    assert "test-secret" not in destination.read_text(encoding="utf-8")
    row = report["cases"][0]
    if case == "invalid_source":
        assert row["status"] == "error"
        assert row["code"] == "LLM_INVALID_RESPONSE"
        assert "result" not in row
    else:
        assert row["status"] == "generated"
        assert all(row["automatic_checks"].values()) == (case == "valid")
        assert row["manual_review"] == "pending"


def test_default_pytest_blocks_unmocked_model_http():
    payload = json.loads(
        (ROOT / "tests/fixtures/policy_context.example.json").read_text(encoding="utf-8")
    )
    context = prepare_policy_context(**payload, allow_examples=True)
    client = GeminiClient(LLMSettings(api_key="test-key", model="gemini-test"))
    with pytest.raises(AssertionError, match="HTTP"):
        client.generate(context, task="summary", allow_examples=True)
