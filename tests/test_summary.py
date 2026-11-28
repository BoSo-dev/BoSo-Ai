import io
import json
from pathlib import Path

import pytest

import boso_ai.llm_client as module
from boso_ai.llm_client import GeminiClient, LLMError, LLMSettings
from boso_ai.policy_context import PolicyContextError
from boso_ai.summary import summarize_policy


@pytest.fixture
def payload():
    path = Path(__file__).parent / "fixtures/policy_context.example.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def reply():
    return {
        "summary": (
            "가상 자료입니다. 안내의 확인 절차를 살펴보세요. 신청 기한은 명시되지 않았습니다."
        ),
        "change_summary": "이전: 안내 확인 / 변경 후: 확인 절차를 살펴보도록 안내합니다.",
        "source_keys": ["sample_notice"],
        "needs_review": True,
        "review_reasons": ["가상 자료이므로 실제 정책 안내에 사용하지 않습니다."],
    }


@pytest.fixture
def model(monkeypatch, reply):
    requests = []

    class Opener:
        def open(self, request, timeout):
            requests.append(request)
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

    monkeypatch.setattr(module, "build_opener", lambda *args: Opener())
    return GeminiClient(LLMSettings(api_key="test-key", model="gemini-test")), requests


def test_summary_pipeline_preserves_current_previous_and_resolves_source_keys(payload, model):
    client, requests = model
    result = summarize_policy(client=client, **payload, allow_examples=True)
    body = json.loads(requests[0].data)
    sent = json.loads(body["contents"][0]["parts"][0]["text"])
    assert sent["policy"]["content"] == payload["policy"]["content"]
    assert sent["previous"]["version_id"] == payload["previous"]["version_id"]
    assert sent["policy"]["effective_until"] is None
    sources = {source["source_key"]: source for source in payload["policy"]["sources"]}
    assert sources[result.source_keys[0]]["url"] == payload["policy"]["sources"][0]["url"]
    assert result.change_summary is not None
    assert result.needs_review


def test_first_version_preserves_absence_of_comparison(payload, reply, model):
    client, _ = model
    payload["previous"] = None
    reply["change_summary"] = None
    result = summarize_policy(client=client, **payload, allow_examples=True)
    assert result.change_summary is None
    assert result.needs_review and result.review_reasons


@pytest.mark.parametrize("first_version", [False, True])
def test_unknown_comparison_cannot_be_marked_reviewed(payload, reply, model, first_version):
    client, _ = model
    if first_version:
        payload["previous"] = None
    for document in (payload["policy"], payload["previous"]):
        if document is not None:
            document["is_example"] = False
            document["sources"][0]["kind"] = "official_page"
    reply.update(change_summary=None, needs_review=False, review_reasons=[])
    with pytest.raises(LLMError) as error:
        summarize_policy(client=client, **payload)
    assert error.value.code == "LLM_INVALID_RESPONSE"


def test_previous_only_source_cannot_be_used_as_current_citation(payload, reply, model):
    client, _ = model
    payload["previous"]["sources"][0]["source_key"] = "old_notice"
    reply["source_keys"] = ["old_notice"]
    with pytest.raises(LLMError) as error:
        summarize_policy(client=client, **payload, allow_examples=True)
    assert error.value.code == "LLM_INVALID_RESPONSE"


@pytest.mark.parametrize("case", ["missing_source", "wrong_policy", "examples_not_allowed"])
def test_invalid_input_never_calls_model(payload, model, case):
    client, requests = model
    if case == "missing_source":
        payload["policy"]["sources"] = []
    elif case == "wrong_policy":
        payload["previous"]["policy_id"] = "00000000-0000-4000-8000-000000000099"
    with pytest.raises(PolicyContextError):
        summarize_policy(client=client, **payload, allow_examples=case != "examples_not_allowed")
    assert requests == []
