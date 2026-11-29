import io
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest
from pydantic import SecretStr

import boso_ai.llm_client as module
from boso_ai.backend import BackendChatError, analyze_policy, chat_settings, generate_chat_reply
from boso_ai.llm_client import GeminiClient, LLMError, LLMSettings
from boso_ai.policy_context import PolicyContextError


def envelope(value):
    return json.dumps(
        {
            "candidates": [
                {"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(value)}]}}
            ]
        }
    ).encode()


@pytest.fixture
def transport(monkeypatch):
    def create(events):
        requests = []

        class Opener:
            def open(self, request, timeout):
                requests.append((request, timeout))
                value = events.pop(0)
                if callable(value):
                    value = value(request)
                if isinstance(value, Exception):
                    raise value
                return io.BytesIO(value)

        monkeypatch.setattr(module, "build_opener", lambda *args: Opener())
        return requests

    return create


@pytest.fixture
def policy_payload():
    payload = json.loads(
        (Path(__file__).parent / "fixtures/policy_context.example.json").read_text(encoding="utf-8")
    )
    payload["policy"]["content"] = "[가상 자료] 재등록 확인은 2026-12-31까지입니다."
    return payload


@pytest.fixture
def policy_replies(policy_payload):
    summary = {
        "summary": "가상 자료의 재등록 확인 안내입니다.",
        "change_summary": None,
        "source_keys": ["sample_notice"],
        "needs_review": True,
        "review_reasons": ["직접 작성한 가상 자료입니다."],
    }
    todos = {
        "eligibility": {
            "age_min": None,
            "age_max": None,
            "region_codes": [],
            "transport_cards": [],
            "transport_modes": [],
            "additional_requirements": [],
            "requires_confirmation": True,
        },
        "actions": [
            {
                "action_key": "check_notice",
                "title": "확인하기",
                "description": "가상 안내 확인",
                "due_date": "2026-12-31",
                "url": policy_payload["policy"]["sources"][0]["url"],
            }
        ],
        "evidence": [
            {
                "action_key": "check_notice",
                "source_key": "sample_notice",
                "quote": policy_payload["policy"]["content"],
            }
        ],
        "needs_review": True,
        "review_reasons": ["가상 자료를 검수해야 합니다."],
    }
    return summary, todos


@pytest.fixture
def backend_settings():
    return SimpleNamespace(
        gemini_api_key=SecretStr("test-secret"),
        gemini_model="gemini-test",
        gemini_timeout_seconds=10,
        gemini_max_output_tokens=128,
    )


@pytest.fixture
def chat_payload():
    return json.loads(
        (Path(__file__).parent / "fixtures/chat_context.example.json").read_text(encoding="utf-8")
    )


def test_policy_analysis_preserves_version_sources_dates_and_single_snapshot(
    policy_payload, policy_replies, transport
):
    summary, todos = policy_replies
    original_content = policy_payload["policy"]["content"]

    def first_response(request):
        policy_payload["policy"]["content"] = "호출 중 원래 사전이 바뀌었습니다."
        return envelope(summary)

    requests = transport([first_response, envelope(todos)])
    result = analyze_policy(
        client=GeminiClient(LLMSettings(api_key="test", model="gemini-test")),
        **policy_payload,
        allow_examples=True,
    )
    sent = [
        json.loads(json.loads(req.data)["contents"][0]["parts"][0]["text"]) for req, _ in requests
    ]
    assert len(sent) == 2
    assert sent[0] == sent[1]
    assert sent[1]["policy"]["content"] == original_content
    output = result.model_dump(mode="json")
    assert output["context"]["policy"]["version_id"] == policy_payload["policy"]["version_id"]
    assert output["context"]["previous"]["version_id"] == policy_payload["previous"]["version_id"]
    assert output["todos"]["actions"][0]["due_date"] == "2026-12-31"
    assert output["todos"]["actions"][0]["url"] == output["context"]["policy"]["sources"][0]["url"]
    assert output["summary"]["change_summary"] is None


def test_invalid_policy_blocks_both_calls(policy_payload, transport):
    requests = transport([])
    policy_payload["policy"]["sources"] = []
    with pytest.raises(PolicyContextError):
        analyze_policy(
            client=GeminiClient(LLMSettings(api_key="test", model="gemini-test")),
            **policy_payload,
            allow_examples=True,
        )
    assert not requests


@pytest.mark.parametrize("failed_task", ["summary", "todos"])
def test_policy_analysis_does_not_return_partial_success(
    failed_task, policy_payload, policy_replies, transport
):
    events = [b"invalid"] if failed_task == "summary" else [envelope(policy_replies[0]), b"invalid"]
    requests = transport(events)
    with pytest.raises(LLMError) as error:
        analyze_policy(
            client=GeminiClient(LLMSettings(api_key="test", model="gemini-test")),
            **policy_payload,
            allow_examples=True,
        )
    assert error.value.code == "LLM_INVALID_RESPONSE"
    assert len(requests) == (1 if failed_task == "summary" else 2)


def test_backend_settings_preserve_limits_and_do_not_read_ai_environment(
    backend_settings, monkeypatch
):
    monkeypatch.setenv("GEMINI_API_KEY", "wrong-environment-secret")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-wrong-environment")
    result = chat_settings(backend_settings)
    assert result.api_key == "test-secret"
    assert result.model == "gemini-test"
    assert result.max_output_tokens == 128
    assert result.timeout_seconds == result.total_timeout_seconds == 10
    assert result.max_attempts == 1
    assert "secret" not in repr(result)


def test_chat_bridge_preserves_wire_contract(backend_settings, chat_payload, transport):
    ref = {"version_id": chat_payload["policies"][0]["version_id"], "source_key": "sample_notice"}
    requests = transport(
        [
            envelope(
                {
                    "answer": "나이와 거주 지역을 확인해 주시겠어요?",
                    "references": [ref],
                    "needs_more_info": False,
                }
            )
        ]
    )
    result = generate_chat_reply(backend_settings, chat_payload)
    assert result.needs_more_info
    assert result.model_dump(mode="json")["references"] == [ref]
    sent = json.loads(requests[0][0].data)
    assert json.loads(sent["contents"][0]["parts"][0]["text"]) == chat_payload
    assert sent["generationConfig"]["maxOutputTokens"] == 128
    assert requests[0][1] <= 10


@pytest.mark.parametrize(
    "failure,status,code",
    [
        (429, 503, "CHAT_PROVIDER_RATE_LIMITED"),
        (401, 503, "CHAT_PROVIDER_UNAVAILABLE"),
        (400, 503, "CHAT_PROVIDER_UNAVAILABLE"),
        (503, 503, "CHAT_PROVIDER_UNAVAILABLE"),
        ("timeout", 503, "CHAT_PROVIDER_UNAVAILABLE"),
        ("json", 502, "CHAT_PROVIDER_INVALID_RESPONSE"),
        ("blocked", 502, "CHAT_PROVIDER_INVALID_RESPONSE"),
    ],
)
def test_chat_bridge_maps_errors_without_retries_or_secret_echo(
    failure, status, code, backend_settings, chat_payload, transport
):
    if isinstance(failure, int):
        event = HTTPError(
            "https://provider.invalid", failure, "secret error", {}, io.BytesIO(b"secret")
        )
    elif failure == "timeout":
        event = TimeoutError("secret error")
    elif failure == "blocked":
        event = b'{"promptFeedback":{"blockReason":"SAFETY"}}'
    else:
        event = b"secret invalid JSON"
    requests = transport([event])
    with pytest.raises(BackendChatError) as error:
        generate_chat_reply(backend_settings, chat_payload)
    assert error.value.status == status
    assert error.value.code == code
    assert error.value.details is None
    assert "secret" not in str(error.value)
    assert error.value.__suppress_context__
    assert len(requests) == 1


def test_chat_config_and_input_errors_are_redacted(backend_settings, transport):
    requests = transport([])
    backend_settings.gemini_api_key = None
    with pytest.raises(BackendChatError) as error:
        generate_chat_reply(backend_settings, {"private_secret": "do-not-echo"})
    assert error.value.code == "CHAT_NOT_CONFIGURED"
    backend_settings.gemini_api_key = SecretStr("test")
    with pytest.raises(BackendChatError) as error:
        generate_chat_reply(backend_settings, {"private_secret": "do-not-echo"})
    assert error.value.code == "CHAT_PROVIDER_UNAVAILABLE"
    assert "private_secret" not in str(error.value)
    assert not requests
