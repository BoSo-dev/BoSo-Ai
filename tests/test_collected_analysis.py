import io
import json
from copy import deepcopy
from pathlib import Path
from urllib.error import HTTPError

import pytest

import boso_ai.llm_client as transport
from boso_ai.backend import analyze_collected_policy
from boso_ai.collected_analysis import CollectedPolicyAnalysis
from boso_ai.collected_context import HASHES, digest, prepare_collected_policy
from boso_ai.collected_validation import (
    OUTPUT_VALIDATOR,
    SCHEMA,
    EvidenceError,
    pointer,
    validate_evidence,
)
from boso_ai.llm_client import GeminiClient, LLMSettings

EXAMPLES = json.loads(
    (Path(__file__).parent / "fixtures/policy-ai-analysis-v1.examples.json").read_text(
        encoding="utf-8"
    )
)["examples"]


def model_reply(output, task):
    value = deepcopy(output[task])
    return {
        "data": value["data"],
        "evidence": [
            {key: item for key, item in e.items() if key not in {"source_key", "source_url"}}
            for e in value["evidence"]
        ],
    }


def envelope(value):
    return json.dumps(
        {
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": json.dumps(value, ensure_ascii=False)}]},
                }
            ]
        },
        ensure_ascii=False,
    ).encode("utf-8")


@pytest.fixture
def client_factory(monkeypatch):
    def make(events, attempts=1):
        class Opener:
            calls = []

            def open(self, request, timeout):
                self.calls.append(json.loads(request.data))
                event = events.pop(0)
                if isinstance(event, Exception):
                    raise event
                return io.BytesIO(event if isinstance(event, bytes) else envelope(event))

        opener = Opener()
        monkeypatch.setattr(transport, "build_opener", lambda *args: opener)
        return GeminiClient(
            LLMSettings(api_key="fake-secret", model="gemini-test", max_attempts=attempts)
        ), opener

    return make


def run(client, example):
    return analyze_collected_policy(
        client=client, packet=example["input"], candidate_id=example["output"]["candidate_id"]
    )


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda e: e["name"])
def test_shared_examples_schema_and_grounding(example):
    OUTPUT_VALIDATOR.check_schema(SCHEMA)
    result = CollectedPolicyAnalysis.model_validate(example["output"])
    assert result.model_dump(mode="json") == example["output"]
    if example["name"] == "invalid_input":
        return
    item = prepare_collected_policy(example["input"], result.candidate_id, "collected-policy-v1")
    for task in ("summary", "extraction"):
        value = example["output"][task]
        if value["status"] == "success":
            validate_evidence(task, value, item)


@pytest.mark.parametrize("example", EXAMPLES[:3], ids=lambda e: e["name"])
def test_new_changed_and_insufficient_information(example, client_factory):
    client, opener = client_factory(
        [model_reply(example["output"], t) for t in ("summary", "extraction")]
    )
    result = run(client, example)
    assert result.status == "success"
    OUTPUT_VALIDATOR.validate(result.model_dump(mode="json"))
    assert result.input_hashes == {key: example["input"]["items"][0][key] for key in HASHES}
    assert len(opener.calls) == 2
    for call in opener.calls:
        payload = json.loads(call["contents"][0]["parts"][0]["text"])
        assert payload["after"] == example["input"]["items"][0]["after"]
        assert "policy_id" not in payload


@pytest.mark.parametrize(
    "error,code",
    [
        (TimeoutError(), "AI_PROVIDER_TIMEOUT"),
        (
            HTTPError("https://provider.invalid", 400, "secret", {}, io.BytesIO()),
            "AI_PROVIDER_REQUEST_REJECTED",
        ),
        (
            HTTPError("https://provider.invalid", 429, "secret", {}, io.BytesIO()),
            "AI_PROVIDER_RATE_LIMITED",
        ),
        (
            HTTPError("https://provider.invalid", 403, "secret", {}, io.BytesIO()),
            "AI_PROVIDER_AUTH_ERROR",
        ),
        (b'{"candidates":[]}', "AI_RESPONSE_INVALID"),
        (RuntimeError("private-value"), "AI_INTERNAL_ERROR"),
    ],
)
def test_partial_errors_and_independent_tasks(error, code, client_factory):
    example = EXAMPLES[0]
    client, opener = client_factory([error, model_reply(example["output"], "extraction")])
    result = run(client, example)
    assert result.status == "partial"
    assert result.summary["error"]["code"] == code
    assert result.summary["data"] is None and result.summary["evidence"] == []
    assert result.extraction["status"] == "success"
    assert "private-value" not in result.model_dump_json()
    assert len(opener.calls) == 2


def test_total_failure_and_no_nested_retries(client_factory):
    client, opener = client_factory([TimeoutError(), TimeoutError()])
    result = run(client, EXAMPLES[0])
    assert result.status == "failed" and result.error is None
    assert len(opener.calls) == 2
    assert result.extraction["error"]["retryable"]
    client, opener = client_factory([], attempts=3)
    result = run(client, EXAMPLES[0])
    assert result.error["code"] == "AI_NOT_CONFIGURED"
    assert result.summary["status"] == result.extraction["status"] == "not_run"
    assert opener.calls == []


@pytest.mark.parametrize(
    "mutation",
    [
        "version",
        "normalization",
        "source",
        "hash",
        "duplicate",
        "count",
        "unchanged",
        "baseline",
        "id",
        "missing",
        "boolean",
        "prompt",
        "policy",
        "raw",
        "nan",
    ],
)
def test_invalid_input_never_calls_model(mutation, client_factory):
    example = deepcopy(EXAMPLES[0])
    packet = example["input"]
    item = packet["items"][0]
    prompt = "collected-policy-v1"
    if mutation == "version":
        packet["contract_version"] = 2
    elif mutation == "normalization":
        packet["normalization_version"] = 2
    elif mutation == "source":
        packet["source_url"] = "https://wrong.invalid"
    elif mutation == "hash":
        item["after_hash"] = "a" * 64
    elif mutation == "duplicate":
        packet["items"] *= 2
    elif mutation == "count":
        packet["counts"]["new"] = 0
    elif mutation == "unchanged":
        item["status"] = "unchanged"
        packet["counts"] = {"new": 0, "changed": 0, "unchanged": 1}
    elif mutation == "baseline":
        packet["mode"] = "baseline"
    elif mutation == "id":
        item["external_id"] = "different"
    elif mutation == "missing":
        del item["after"]
    elif mutation == "boolean":
        packet["contract_version"] = True
    elif mutation == "prompt":
        prompt = " "
    elif mutation == "policy":
        item["policy_key"] = "invented"
    elif mutation == "raw":
        item["after"]["detail"]["unknown"] = "changed"
    elif mutation == "nan":
        item["after"]["detail"]["unknown"] = float("nan")
    client, opener = client_factory([])
    result = analyze_collected_policy(
        client=client,
        packet=packet,
        candidate_id=example["output"]["candidate_id"],
        prompt_version=prompt,
    )
    assert result.status == "failed" and result.error["code"] == "AI_INVALID_INPUT"
    assert opener.calls == []


def test_input_size_limit_before_calls(client_factory):
    example = deepcopy(EXAMPLES[0])
    item = example["input"]["items"][0]
    item["after"]["detail"]["large"] = "x" * (256 * 1024)
    from boso_ai.collected_context import business_payload

    item["after_raw_hash"] = digest(item["after"])
    item["after_hash"] = digest(business_payload(item["after"]))
    client, opener = client_factory([])
    result = run(client, example)
    assert result.error["code"] == "AI_INPUT_TOO_LARGE" and opener.calls == []


@pytest.mark.parametrize(
    "mutation",
    [
        "quote",
        "pointer",
        "source_key",
        "side",
        "target",
        "number",
        "date",
        "url",
        "action_id",
        "duplicate_action",
        "parent_date",
        "condition",
        "empty_evidence",
        "kind",
    ],
)
def test_bad_model_response_is_not_usable(mutation, client_factory):
    example = EXAMPLES[0]
    extraction = model_reply(example["output"], "extraction")
    evidence = extraction["evidence"][0]
    action = extraction["data"]["actions"][0]
    if mutation == "quote":
        evidence["quote"] = "invented-quote"
    elif mutation == "pointer":
        evidence["field_path"] = "/detail/not-found"
    elif mutation == "source_key":
        evidence["source_key"] = "invented"
    elif mutation == "side":
        evidence["side"] = "before"
    elif mutation == "target":
        evidence["targets"] = ["/does-not-exist"]
    elif mutation == "number":
        extraction["data"]["benefits"] = "월 999,999원"
    elif mutation == "date":
        action["due_date"] = "2026-12-30"
    elif mutation == "url":
        action["url"] = "https://invented.invalid"
    elif mutation == "action_id":
        action["evidence_ids"] = ["absent"]
    elif mutation == "duplicate_action":
        extraction["data"]["actions"].append(deepcopy(action))
    elif mutation == "parent_date":
        for e in extraction["evidence"]:
            e["targets"] = ["/actions/0" if t == "/actions/0/due_date" else t for t in e["targets"]]
    elif mutation == "condition":
        extraction["data"]["eligibility"]["age_min"] = 130
    elif mutation == "empty_evidence":
        extraction["evidence"] = []
    elif mutation == "kind":
        action["kind"] = "unknown"
    client, _ = client_factory([model_reply(example["output"], "summary"), extraction])
    result = run(client, example)
    assert result.status == "partial"
    assert result.extraction["error"]["code"] in {"AI_EVIDENCE_INVALID", "AI_RESPONSE_INVALID"}
    assert result.extraction["data"] is None


def test_pointer_escaping_and_non_string_or_invalid_indices():
    assert pointer({"a/b": {"x~y": "text"}}, "/a~1b/x~0y") == "text"
    for path in ("/a~2b", "/items/01", "/items/-1", "/items/2"):
        with pytest.raises(EvidenceError):
            pointer({"items": ["only"]}, path)


def test_same_snapshot_and_multi_candidate_selection(client_factory, monkeypatch):
    example = deepcopy(EXAMPLES[0])
    packet = example["input"]
    other = deepcopy(packet["items"][0])
    other["candidate_id"] = "22222222-2222-4222-8222-222222222222"
    other["external_id"] = "other"
    for section in ("listing", "detail"):
        other["after"][section]["서비스ID"] = "other"
    from boso_ai.collected_context import business_payload

    other["after_hash"] = digest(business_payload(other["after"]))
    other["after_raw_hash"] = digest(other["after"])
    packet["items"].append(other)
    packet["counts"]["new"] = 2
    client, opener = client_factory(
        [model_reply(example["output"], task) for task in ("summary", "extraction")]
    )
    original = client.generate_structured

    def change_caller_input(**kwargs):
        packet["items"][0]["after"]["detail"]["지원내용"] = "MUTATED"
        return original(**kwargs)

    monkeypatch.setattr(client, "generate_structured", change_caller_input)
    assert run(client, example).status == "success"
    for call in opener.calls:
        payload = json.loads(call["contents"][0]["parts"][0]["text"])
        assert payload["after"]["detail"]["지원내용"] != "MUTATED"
        assert payload["after"]["detail"]["서비스ID"] == "EXAMPLE_001"


def test_conflicting_or_relative_period_remains_unknown(client_factory):
    example = deepcopy(EXAMPLES[2])
    after = example["input"]["items"][0]["after"]
    after["detail"]["사업기간"] = "적용 시작은 2026-12-01이며 다른 안내는 내년 1월입니다."
    from boso_ai.collected_context import business_payload

    item = example["input"]["items"][0]
    item["after_hash"] = digest(business_payload(after))
    item["after_raw_hash"] = digest(after)
    extraction = model_reply(example["output"], "extraction")
    extraction["data"]["additional_checks"] = ["원본의 적용 기간이 상충해 추가 검수가 필요합니다."]
    client, _ = client_factory([model_reply(example["output"], "summary"), extraction])
    result = run(client, example)
    assert result.status == "success"
    period = result.extraction["data"]["effective_period"]
    assert period["start_date"] is None and period["end_date"] is None


def test_evaluation_dry_run_never_reads_settings(tmp_path, monkeypatch):
    import runpy

    module = runpy.run_path(str(Path(__file__).parents[1] / "scripts/evaluate_collected.py"))

    def forbidden():
        raise AssertionError("must not read live settings")

    monkeypatch.setattr(LLMSettings, "from_env", forbidden)
    output = tmp_path / "dry-run.json"
    assert module["main"](["--output", str(output)]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["mode"] == "dry_run" and len(report["cases"]) == 3
    assert all(case["actual"] is None for case in report["cases"])


def test_target_age_change_keeps_before_after_evidence(client_factory):
    from boso_ai.collected_context import business_payload

    example = deepcopy(EXAMPLES[1])
    item = example["input"]["items"][0]
    old = item["before"]["detail"]["지원대상"]
    new = old.replace("19", "35")
    item["after"]["detail"]["지원대상"] = new
    item["after_raw_hash"] = digest(item["after"])
    item["after_hash"] = digest(business_payload(item["after"]))
    summary = model_reply(example["output"], "summary")
    summary["data"]["summary"] = summary["data"]["summary"].replace("19", "35")
    extraction = model_reply(example["output"], "extraction")
    data = extraction["data"]
    data["target_description"] = new
    data["eligibility"]["age_min"] = 35
    data["eligibility"]["additional_requirements"] = [
        value.replace("19", "35") for value in data["eligibility"]["additional_requirements"]
    ]
    index = len(data["changes"])
    prefix = f"/changes/{index}"
    data["changes"].append(
        {
            "field": "target_description",
            "change_type": "modified",
            "before": old,
            "after": new,
            "description": "나이 조건이 19세에서 35세로 변경되었습니다.",
        }
    )
    for task in (summary, extraction):
        for evidence in task["evidence"]:
            if evidence["side"] == "after" and evidence["field_path"] == "/detail/지원대상":
                evidence["quote"] = evidence["quote"].replace("19", "35")
    for side, quote in (("before", old), ("after", new)):
        extraction["evidence"].append(
            {
                "evidence_id": "age_" + side,
                "side": side,
                "field_path": "/detail/지원대상",
                "quote": quote,
                "targets": [prefix + "/" + side, prefix + "/description"],
            }
        )
    client, _ = client_factory([summary, extraction])
    result = run(client, example)
    assert result.status == "success"
    assert result.extraction["data"]["eligibility"]["age_min"] == 35
    assert result.extraction["data"]["changes"][-1]["before"] == old


@pytest.mark.parametrize("review", [False, True])
def test_relative_action_deadline_requires_review(review, client_factory):
    from boso_ai.collected_context import business_payload

    example = deepcopy(EXAMPLES[0])
    item = example["input"]["items"][0]
    item["after"]["detail"]["신청행동"] = "내년 1월 말까지 공식 누리집에서 신청하세요."
    item["after_hash"] = digest(business_payload(item["after"]))
    item["after_raw_hash"] = digest(item["after"])
    response = model_reply(example["output"], "extraction")
    action = response["data"]["actions"][0]
    action.update(
        due_date=None,
        description=item["after"]["detail"]["신청행동"],
        needs_review=review,
        review_reasons=["상대 날짜 확인 필요"] if review else [],
    )
    for entry in response["evidence"]:
        if entry["field_path"] == "/detail/신청행동":
            entry["quote"] = item["after"]["detail"]["신청행동"]
    client, _ = client_factory([model_reply(example["output"], "summary"), response])
    result = run(client, example)
    assert result.extraction["status"] == ("success" if review else "failed")
