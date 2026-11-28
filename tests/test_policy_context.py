import json
from datetime import date, datetime
from pathlib import Path
from uuid import UUID

import pytest

from boso_ai.policy_context import PolicyContextError, prepare_policy_context


@pytest.fixture
def payload():
    path = Path(__file__).parent / "fixtures" / "policy_context.example.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_preserves_versions_original_text_and_source_metadata(payload):
    context = prepare_policy_context(**payload, allow_examples=True)
    assert context.reference_date == date(2026, 11, 29)
    assert context.policy.content == payload["policy"]["content"]
    assert context.policy.version_id == UUID(payload["policy"]["version_id"])
    assert context.policy.effective_until is None
    assert context.previous.content == payload["previous"]["content"]
    assert context.previous.sources[0].url == payload["previous"]["sources"][0]["url"]
    assert context.policy.sources[0].usage_note == payload["policy"]["sources"][0]["usage_note"]
    payload["policy"]["sources"][0]["title"] = "changed after preparation"
    assert context.policy.sources[0].title != "changed after preparation"


def test_first_version_and_backend_python_values(payload):
    payload["previous"] = None
    payload["reference_date"] = date(2026, 11, 29)
    payload["policy"]["policy_id"] = UUID(payload["policy"]["policy_id"])
    payload["policy"]["effective_from"] = date(2026, 11, 1)
    payload["policy"]["eligibility"] = {"requires_confirmation": True}
    context = prepare_policy_context(**payload, allow_examples=True)
    assert context.previous is None
    assert context.policy.effective_from == date(2026, 11, 1)


def test_examples_require_explicit_opt_in(payload):
    with pytest.raises(PolicyContextError, match="opt-in"):
        prepare_policy_context(**payload)


def test_non_example_snapshot_shape_preserves_multiple_sources(payload):
    # 가상 자료로 입력 형태만 검증하며 공식 출처 검수를 의미하지 않는다.
    for document in (payload["policy"], payload["previous"]):
        document["is_example"] = False
        document["sources"][0]["kind"] = "official_page"
    extra_source = dict(payload["policy"]["sources"][0], source_key="second_notice")
    payload["policy"]["sources"].append(extra_source)
    context = prepare_policy_context(**payload)
    assert not context.policy.is_example
    assert [source.source_key for source in context.policy.sources] == [
        "sample_notice",
        "second_notice",
    ]
    assert context.previous.version == 1


def test_missing_example_marker_is_not_assumed_to_be_real(payload):
    del payload["policy"]["is_example"]
    with pytest.raises(PolicyContextError, match="is_example"):
        prepare_policy_context(**payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("content", "  "),
        ("policy_id", "not-a-uuid"),
        ("version", True),
        ("version", 0),
        ("sources", []),
        ("effective_from", "2026-02-30"),
        ("effective_until", "2026-10-01"),
    ],
)
def test_invalid_policy_is_rejected_without_echoing_content(payload, field, value):
    payload["policy"][field] = value
    with pytest.raises(PolicyContextError) as error:
        prepare_policy_context(**payload, allow_examples=True)
    assert payload["previous"]["content"] not in str(error.value)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("url", "http://example.invalid"),
        ("url", "https://example.invalid/?key=secret"),
        ("reuse_confirmed", False),
        ("kind", "official_page"),
    ],
)
def test_unreviewed_or_mismatched_source_is_rejected(payload, field, value):
    payload["policy"]["sources"][0][field] = value
    with pytest.raises(PolicyContextError):
        prepare_policy_context(**payload, allow_examples=True)


def test_duplicate_source_keys_are_rejected(payload):
    payload["policy"]["sources"] *= 2
    with pytest.raises(PolicyContextError, match="duplicate"):
        prepare_policy_context(**payload, allow_examples=True)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("policy_id", "00000000-0000-4000-8000-000000000009"),
        ("version", 2),
        ("effective_from", "2026-12-01"),
    ],
)
def test_unrelated_or_newer_previous_version_is_rejected(payload, field, value):
    payload["previous"][field] = value
    payload["previous"]["effective_until"] = None
    with pytest.raises(PolicyContextError, match="previous"):
        prepare_policy_context(**payload, allow_examples=True)


def test_reference_date_rejects_datetime(payload):
    payload["reference_date"] = datetime(2026, 11, 29)
    with pytest.raises(PolicyContextError, match="reference_date"):
        prepare_policy_context(**payload, allow_examples=True)
