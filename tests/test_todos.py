import io
import json
from pathlib import Path

import pytest

import boso_ai.llm_client as module
from boso_ai.llm_client import GeminiClient, LLMError, LLMSettings
from boso_ai.policy_context import PolicyContextError
from boso_ai.todos import extract_policy_todos


@pytest.fixture
def payload():
    path = Path(__file__).parent / "fixtures/policy_context.example.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["policy"]["content"] = "[가상 자료] K-패스 이용자는 재등록을 확인하세요."
    return data


@pytest.fixture
def reply(payload):
    return {
        "eligibility": {
            "age_min": None,
            "age_max": None,
            "region_codes": [],
            "transport_cards": ["k_pass"],
            "transport_modes": [],
            "additional_requirements": [],
            "requires_confirmation": True,
        },
        "actions": [
            {
                "action_key": "reregister",
                "title": "재등록 확인",
                "description": "가상 안내의 재등록 절차를 확인하세요.",
                "due_date": None,
                "url": None,
            }
        ],
        "evidence": [
            {
                "action_key": "reregister",
                "source_key": "sample_notice",
                "quote": payload["policy"]["content"],
            }
        ],
        "needs_review": True,
        "review_reasons": ["가상 자료이므로 대상 조건과 절차를 검수해야 합니다."],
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


def test_extract_pipeline_preserves_policy_versions_and_backend_fields(payload, model):
    client, requests = model
    payload["policy"]["user_id"] = "do-not-send"
    result = extract_policy_todos(client=client, **payload, allow_examples=True)
    body = json.loads(requests[0].data)
    sent = json.loads(body["contents"][0]["parts"][0]["text"])
    assert sent["policy"]["content"] == payload["policy"]["content"]
    assert sent["previous"]["version_id"] == payload["previous"]["version_id"]
    assert "user_id" not in sent["policy"]
    assert set(result.model_dump()) == {
        "eligibility",
        "actions",
        "evidence",
        "needs_review",
        "review_reasons",
    }
    assert result.actions[0].action_key == "reregister"
    assert result.actions[0].due_date is None
    assert result.eligibility.transport_cards == ["k_pass"]


def test_first_version_does_not_need_comparison_to_extract_actions(payload, model):
    client, _ = model
    payload["previous"] = None
    result = extract_policy_todos(client=client, **payload, allow_examples=True)
    assert result.actions[0].action_key == "reregister"
    assert "change_summary" not in result.model_dump()


def test_no_required_action_can_return_empty_candidate(payload, reply, model):
    client, _ = model
    payload["policy"]["content"] = "[가상 자료] 별도 신청 절차 없이 이용 안내를 확인할 수 있습니다."
    reply.update(actions=[], evidence=[])
    result = extract_policy_todos(client=client, **payload, allow_examples=True)
    assert result.actions == [] and result.evidence == []


@pytest.mark.parametrize("actions_present", [False, True])
def test_unknown_conditions_cannot_hide_review_requirement(payload, reply, model, actions_present):
    client, _ = model
    for document in (payload["policy"], payload["previous"]):
        document["is_example"] = False
        document["sources"][0]["kind"] = "official_page"
    if not actions_present:
        reply.update(actions=[], evidence=[])
    reply.update(needs_review=False, review_reasons=[])
    with pytest.raises(LLMError) as error:
        extract_policy_todos(client=client, **payload)
    assert error.value.code == "LLM_INVALID_RESPONSE"


@pytest.mark.parametrize(
    ("quote", "valid"),
    [
        ("재등록 확인 기한은 2026-12-31입니다.", True),
        ("재등록 확인 기한은 2026-12-310으로 잘못 표기되었습니다.", False),
        ("참조 번호는 12026-12-31입니다.", False),
        ("재등록 확인 기한은 12월 말입니다.", False),
        ("재등록 확인 기한은 명시되어 있지 않습니다.", False),
    ],
)
def test_deadline_requires_complete_date_in_current_evidence(payload, reply, model, quote, valid):
    client, _ = model
    payload["policy"]["content"] = quote
    reply["evidence"][0]["quote"] = quote
    reply["actions"][0]["due_date"] = "2026-12-31"
    if valid:
        result = extract_policy_todos(client=client, **payload, allow_examples=True)
        assert result.actions[0].due_date == "2026-12-31"
    else:
        with pytest.raises(LLMError) as error:
            extract_policy_todos(client=client, **payload, allow_examples=True)
        assert error.value.code == "LLM_INVALID_RESPONSE"


def test_previous_only_instruction_is_not_current_evidence(payload, reply, model):
    client, _ = model
    reply["evidence"][0]["quote"] = payload["previous"]["content"]
    with pytest.raises(LLMError) as error:
        extract_policy_todos(client=client, **payload, allow_examples=True)
    assert error.value.code == "LLM_INVALID_RESPONSE"


@pytest.mark.parametrize("case", ["source", "example", "version"])
def test_invalid_policy_never_calls_model(payload, model, case):
    client, requests = model
    if case == "source":
        payload["policy"]["sources"] = []
    elif case == "version":
        payload["previous"]["version"] = payload["policy"]["version"]
    with pytest.raises(PolicyContextError):
        extract_policy_todos(client=client, **payload, allow_examples=case != "example")
    assert requests == []
