"""백엔드 정책 스냅샷에서 AI에 필요한 원문과 출처만 분리한다."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit
from uuid import UUID


class PolicyContextError(ValueError):
    """정책 입력 오류. 원문이나 입력 값을 오류 메시지에 포함하지 않는다."""


def _text(data: Mapping, field: str) -> str:
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        raise PolicyContextError(f"{field}: non-empty string required")
    return value


def _day(value: object, field: str) -> date:
    if type(value) is date:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise PolicyContextError(f"{field}: YYYY-MM-DD required")


def _uuid(data: Mapping, field: str) -> UUID:
    value = data.get(field)
    if isinstance(value, UUID):
        return value
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            pass
    raise PolicyContextError(f"{field}: UUID required")


@dataclass(frozen=True)
class PolicySource:
    source_key: str
    kind: str
    url: str
    title: str
    external_id: str | None
    checked_on: date
    usage_note: str
    reuse_confirmed: bool

    @classmethod
    def from_mapping(cls, data: Mapping) -> "PolicySource":
        if not isinstance(data, Mapping):
            raise PolicyContextError("source: object required")
        key = _text(data, "source_key")
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", key):
            raise PolicyContextError("source_key: invalid key")
        kind = data.get("kind")
        if kind not in ("public_api", "official_page", "example"):
            raise PolicyContextError("kind: invalid source kind")
        url = _text(data, "url")
        try:
            parsed = urlsplit(url)
            valid = (
                parsed.scheme == "https"
                and parsed.hostname
                and parsed.username is None
                and parsed.password is None
                and parsed.port in (None, 443)
                and not parsed.query
                and not parsed.fragment
                and not any(c.isspace() or ord(c) < 32 for c in url)
            )
        except ValueError:
            valid = False
        if not valid:
            raise PolicyContextError("url: public HTTPS source required")
        external_id = data.get("external_id")
        if external_id is not None and (
            not isinstance(external_id, str) or not external_id.strip()
        ):
            raise PolicyContextError("external_id: string or null required")
        if data.get("reuse_confirmed") is not True:
            raise PolicyContextError("reuse_confirmed: source review required")
        return cls(
            key,
            kind,
            url,
            _text(data, "title"),
            external_id,
            _day(data.get("checked_on"), "checked_on"),
            _text(data, "usage_note"),
            True,
        )


@dataclass(frozen=True)
class PolicyDocument:
    policy_id: UUID
    version_id: UUID
    policy_key: str
    version: int
    title: str
    content: str
    effective_from: date
    effective_until: date | None
    is_example: bool
    sources: tuple[PolicySource, ...]

    @classmethod
    def from_mapping(cls, data: Mapping) -> "PolicyDocument":
        if not isinstance(data, Mapping):
            raise PolicyContextError("policy: object required")
        version = data.get("version")
        if type(version) is not int or version < 1:
            raise PolicyContextError("version: positive integer required")
        key = _text(data, "policy_key")
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", key):
            raise PolicyContextError("policy_key: invalid key")
        start = _day(data.get("effective_from"), "effective_from")
        end_value = data.get("effective_until")
        end = None if end_value is None else _day(end_value, "effective_until")
        if end is not None and end < start:
            raise PolicyContextError("effective_until: precedes effective_from")
        example = data.get("is_example")
        if type(example) is not bool:
            raise PolicyContextError("is_example: boolean required")
        raw_sources = data.get("sources")
        if not isinstance(raw_sources, (list, tuple)) or not 1 <= len(raw_sources) <= 10:
            raise PolicyContextError("sources: 1 to 10 sources required")
        sources = tuple(PolicySource.from_mapping(source) for source in raw_sources)
        if len({source.source_key for source in sources}) != len(sources):
            raise PolicyContextError("sources: duplicate source_key")
        if any((source.kind == "example") != example for source in sources):
            raise PolicyContextError("sources: example and real sources must not be mixed")
        return cls(
            _uuid(data, "policy_id"),
            _uuid(data, "version_id"),
            key,
            version,
            _text(data, "title"),
            _text(data, "content"),
            start,
            end,
            example,
            sources,
        )


@dataclass(frozen=True)
class PolicyContext:
    reference_date: date
    policy: PolicyDocument
    previous: PolicyDocument | None


def prepare_policy_context(
    *,
    reference_date: date | str,
    policy: Mapping,
    previous: Mapping | None = None,
    allow_examples: bool = False,
) -> PolicyContext:
    """검수된 백엔드 스냅샷을 받는다. 네트워크·DB·모델 호출은 수행하지 않는다."""
    current = PolicyDocument.from_mapping(policy)
    earlier = None if previous is None else PolicyDocument.from_mapping(previous)
    if current.is_example and not allow_examples:
        raise PolicyContextError("is_example: examples require explicit opt-in")
    if earlier is not None and (
        earlier.policy_id != current.policy_id
        or earlier.policy_key != current.policy_key
        or earlier.version_id == current.version_id
        or earlier.version >= current.version
        or earlier.effective_from > current.effective_from
        or earlier.is_example != current.is_example
    ):
        raise PolicyContextError("previous: incompatible policy version")
    return PolicyContext(_day(reference_date, "reference_date"), current, earlier)
