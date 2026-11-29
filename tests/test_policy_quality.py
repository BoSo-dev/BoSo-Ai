import io
import json
import runpy
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from test_collected_analysis import EXAMPLES, envelope, model_reply
from test_collected_analysis import client_factory as _client_factory

import boso_ai.llm_client as transport
from boso_ai.backend import analyze_collected_policy
from boso_ai.collected_context import business_payload, digest
from boso_ai.collected_validation import pointer, task_schema, validate_evidence
from boso_ai.llm_client import LLMSettings
from boso_ai.prompts import COLLECTED_EXTRACTION_INSTRUCTION

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize("task", ["summary", "extraction"])
def test_generation_grammar_restricts_choices_without_mutating_receiver(task):
    schema = task_schema(task)
    original = deepcopy(schema)
    payload = {
        "before": None,
        "after": {
            "detail": {
                "혜택/금액~": "월 10,000원",
                "url": "https://www.gov.kr",
                "unsafe": "https://www.gov.kr/?q=x",
            }
        },
    }
    saved = deepcopy(payload)
    generated = transport._structured_generation_schema(schema, payload)
    properties = generated["$defs"]["evidence"]["properties"]
    assert "/detail/혜택~1금액~0" in properties["field_path"]["enum"]
    targets = properties["targets"]
    assert targets["minItems"] == 1
    assert all(
        path.startswith("/") and not path.startswith("/data/") for path in targets["items"]["enum"]
    )
    if task == "extraction":
        assert "/changes/0" in targets["items"]["enum"]
        assert "/actions/0/due_date" in targets["items"]["enum"]
        assert generated["$defs"]["action"]["properties"]["url"]["anyOf"][0]["enum"] == [
            "https://www.gov.kr"
        ]
    assert schema == original
    assert payload == saved
    # 생성 선택지가 수신 계약의 허용 경로를 축소하지 않는다.
    assert "enum" not in task_schema(task)["$defs"]["evidence"]["properties"]["targets"]["items"]


def test_generation_url_is_null_when_raw_has_only_query_urls():
    generated = transport._structured_generation_schema(
        task_schema("extraction"),
        {"after": {"url": "https://www.gov.kr/?q=x"}, "before": None},
    )
    assert generated["$defs"]["action"]["properties"]["url"] == {"type": "null"}


@pytest.fixture(name="client_factory")
def shared_factory(monkeypatch):
    return _client_factory.__wrapped__(monkeypatch)


@pytest.mark.parametrize("replace_escapes", [False, True])
def test_gov24_literal_newline_quote_is_not_normalized(client_factory, replace_escapes):
    example = deepcopy(EXAMPLES[0])
    item = example["input"]["items"][0]
    value = item["after"]["detail"]["지원내용"] + r"\r\n추가 안내"
    item["after"]["detail"]["지원내용"] = value
    item["after_hash"] = digest(business_payload(item["after"]))
    item["after_raw_hash"] = digest(item["after"])
    extraction = model_reply(example["output"], "extraction")
    for evidence in extraction["evidence"]:
        if evidence["field_path"] == "/detail/지원내용":
            evidence["quote"] = value.replace(r"\r\n", "\r\n") if replace_escapes else value
    client, _ = client_factory([model_reply(example["output"], "summary"), extraction])
    result = analyze_collected_policy(
        client=client, packet=example["input"], candidate_id=example["output"]["candidate_id"]
    )
    if replace_escapes:
        assert result.status == "partial"
        assert result.extraction["error"]["code"] == "AI_EVIDENCE_INVALID"
    else:
        assert result.status == "success"


def test_few_shot_example_is_schema_and_grounding_valid():
    raw = COLLECTED_EXTRACTION_INSTRUCTION.split("예시 after.detail:\n", 1)[1]
    source, rest = raw.split("\n예시 응답:\n", 1)
    response = json.loads(rest.split("\n\n변경 연결 예:", 1)[0])
    item = {
        "before": None,
        "after": {"listing": {}, "detail": json.loads(source), "support_conditions": []},
    }
    Draft202012Validator(task_schema("extraction"), format_checker=FormatChecker()).validate(
        response
    )
    validate_evidence("extraction", response, item)


def test_source_path_catalog_is_derived_without_changing_raw(client_factory):
    example = deepcopy(EXAMPLES[0])
    item = example["input"]["items"][0]
    item["after"]["detail"]["혜택/금액~안내"] = "월 10,000원"
    item["after_hash"] = digest(business_payload(item["after"]))
    item["after_raw_hash"] = digest(item["after"])
    client, opener = client_factory(
        [model_reply(example["output"], task) for task in ("summary", "extraction")]
    )
    result = analyze_collected_policy(
        client=client, packet=example["input"], candidate_id=example["output"]["candidate_id"]
    )
    assert result.status == "success"
    for call in opener.calls:
        payload = json.loads(call["contents"][0]["parts"][0]["text"])
        assert payload["after"] == item["after"]
        assert "/detail/혜택~1금액~0안내" in payload["source_paths"]["after"]
        for path in payload["source_paths"]["after"]:
            assert isinstance(pointer(item["after"], path), str)


@pytest.mark.parametrize(
    "filename,case_index,task",
    [
        ("live-current-source.json", 0, "extraction"),
        ("live-current-source.json", 1, "extraction"),
        ("live-final.json", 2, "summary"),
        ("live-release-check.json", 1, "extraction"),
        ("live-verified.json", 1, "extraction"),
    ],
)
def test_historical_bad_responses_still_fail(filename, case_index, task, client_factory):
    report = json.loads(
        (ROOT / "evidence/collected-policy-analysis" / filename).read_text(encoding="utf-8")
    )
    case = report["cases"][case_index]
    client, _ = client_factory(case["model_responses"].copy())
    result = analyze_collected_policy(
        client=client, packet=case["input"], candidate_id=case["expected"]["candidate_id"]
    )
    assert getattr(result, task)["status"] == "failed"
    assert getattr(result, task)["error"]["code"] == "AI_EVIDENCE_INVALID"
    assert getattr(result, task)["data"] is None


@pytest.mark.parametrize("malformed", [False, True])
def test_evaluator_counts_failures_tokens_and_preserves_transport(malformed, tmp_path, monkeypatch):
    example = EXAMPLES[0]
    cases = {
        "version": 1,
        "cases": [
            {
                "id": "synthetic-test",
                "data_kind": "synthetic",
                "packet": example["input"],
                "candidate_id": example["output"]["candidate_id"],
                "expect": {"age_min": 19},
            }
        ],
    }
    dataset, output = tmp_path / "dataset.json", tmp_path / "report.json"
    dataset.write_text(json.dumps(cases), encoding="utf-8")
    original = dataset.read_bytes()
    events = []
    for task in ("summary", "extraction"):
        data = json.loads(envelope(model_reply(example["output"], task)))
        data["usageMetadata"] = {
            "promptTokenCount": 10,
            "candidatesTokenCount": 20,
            "totalTokenCount": 30,
        }
        events.append(json.dumps(data).encode())
    if malformed:
        events[1] = b"not-json"

    class Opener:
        def open(self, request, timeout):
            response = io.BytesIO(events.pop(0))
            response.status = 200
            return response

    monkeypatch.setattr(transport, "build_opener", lambda *args: Opener())
    monkeypatch.setattr(
        LLMSettings,
        "from_env",
        lambda: LLMSettings(
            api_key="fake-only",
            model="gemini-3.5-flash-lite",
            max_attempts=1,
        ),
    )
    runner = runpy.run_path(str(ROOT / "scripts/evaluate_policy_quality.py"))
    code = runner["main"](
        [
            "--live",
            "--label",
            "test",
            "--repeat",
            "1",
            "--dataset",
            str(dataset),
            "--output",
            str(output),
        ]
    )
    report = json.loads(output.read_text(encoding="utf-8"))
    assert dataset.read_bytes() == original
    assert report["metrics"]["complete"] and report["metrics"]["api_requests"] == 2
    assert report["metrics"]["tokens_observed"]["totalTokenCount"] == (30 if malformed else 60)
    assert report["metrics"]["model_schema_pass_rate"] == (0.5 if malformed else 1)
    assert code == int(malformed)
    if malformed:
        assert report["entries"][0]["output"]["status"] == "partial"
        assert (
            report["entries"][0]["output"]["extraction"]["error"]["code"] == "AI_RESPONSE_INVALID"
        )
