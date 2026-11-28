"""AI 내부 결과 계약. 백엔드 등록·개인화 판정 결과가 아니다."""

import re
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from boso_ai.policy_context import PolicyContext

Text = Annotated[str, StringConstraints(min_length=1, max_length=10000, pattern=r"\S")]
Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
VersionId = Annotated[
    UUID, BeforeValidator(lambda value: UUID(value) if isinstance(value, str) else value)
]
Region = Literal[
    "seoul",
    "busan",
    "daegu",
    "incheon",
    "gwangju",
    "daejeon",
    "ulsan",
    "sejong",
    "gyeonggi",
    "gangwon",
    "chungbuk",
    "chungnam",
    "jeonbuk",
    "jeonnam",
    "gyeongbuk",
    "gyeongnam",
    "jeju",
]


class CandidateModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class ChatReference(CandidateModel):
    version_id: VersionId
    source_key: Key


class ChatReply(CandidateModel):
    """기존 백엔드 ModelReply와 동일한 필드. URL·사용자 To-Do는 서버가 구성한다."""

    answer: Annotated[Text, Field(max_length=4000)]
    references: list[ChatReference] = Field(max_length=10)
    needs_more_info: bool


class ReviewCandidate(CandidateModel):
    needs_review: bool
    review_reasons: list[Text] = Field(max_length=20)

    @model_validator(mode="after")
    def consistent_review(self):
        if self.needs_review != bool(self.review_reasons):
            raise ValueError("review flag and reasons must agree")
        return self


class SummaryCandidate(ReviewCandidate):
    summary: Annotated[
        Text,
        Field(max_length=1000, description="현재 원문에 근거한 한국어 대상·핵심 내용·절차 요약"),
    ]
    change_summary: (
        Annotated[
            Text,
            Field(max_length=2000, description="이전 원문과 확인된 변경 비교. 비교 불가는 null"),
        ]
        | None
    )
    source_keys: list[Key] = Field(
        min_length=1, max_length=10, description="현재 policy.sources에 있는 근거 키"
    )


class EligibilityCandidate(CandidateModel):
    age_min: int | None = Field(ge=0, le=150)
    age_max: int | None = Field(ge=0, le=150)
    region_codes: list[Region] = Field(max_length=17)
    transport_cards: list[Literal["k_pass", "climate_card"]] = Field(max_length=2)
    transport_modes: list[Literal["bus", "subway"]] = Field(max_length=2)
    additional_requirements: list[Text] = Field(max_length=20)
    requires_confirmation: bool

    @model_validator(mode="after")
    def consistent_conditions(self):
        if self.age_min is not None and self.age_max is not None and self.age_min > self.age_max:
            raise ValueError("invalid age range")
        for values in (self.region_codes, self.transport_cards, self.transport_modes):
            if len(values) != len(set(values)):
                raise ValueError("duplicate condition")
        uncertain = (
            self.additional_requirements
            or "climate_card" in self.transport_cards
            or not any(
                (
                    self.age_min is not None,
                    self.age_max is not None,
                    self.region_codes,
                    self.transport_cards,
                    self.transport_modes,
                )
            )
        )
        if uncertain and not self.requires_confirmation:
            raise ValueError("unresolved conditions need confirmation")
        return self


class ActionCandidate(CandidateModel):
    action_key: Key
    title: Annotated[Text, Field(max_length=200)]
    description: Text
    due_date: str | None
    url: Annotated[str, Field(min_length=1, max_length=2048)] | None

    @field_validator("due_date")
    @classmethod
    def valid_due_date(cls, value):
        if value is not None:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                raise ValueError("ISO date required")
            date.fromisoformat(value)
        return value


class ActionEvidence(CandidateModel):
    action_key: Key
    source_key: Key
    quote: Text


class TodoCandidate(ReviewCandidate):
    eligibility: EligibilityCandidate
    actions: list[ActionCandidate] = Field(max_length=30)
    evidence: list[ActionEvidence] = Field(max_length=90)

    @model_validator(mode="after")
    def unresolved_conditions_require_review(self):
        if self.eligibility.requires_confirmation and not self.needs_review:
            raise ValueError("unresolved conditions require review")
        return self


def validate_grounding(result: SummaryCandidate | TodoCandidate, context: PolicyContext) -> None:
    """참조·직접 인용·명시적 날짜만 검사한다. 의미·자격의 사실 검수는 별도다."""
    keys = {source.source_key for source in context.policy.sources}
    if context.policy.is_example and not result.needs_review:
        raise ValueError("example requires review")
    if isinstance(result, SummaryCandidate):
        if (
            len(result.source_keys) != len(set(result.source_keys))
            or not set(result.source_keys) <= keys
        ):
            raise ValueError("unknown or duplicate source")
        if context.previous is None and (
            result.change_summary is not None or not result.needs_review
        ):
            raise ValueError("previous version missing")
        if result.change_summary is None and not result.needs_review:
            raise ValueError("unconfirmed comparison requires review")
        return
    actions = {action.action_key: action for action in result.actions}
    if len(actions) != len(result.actions):
        raise ValueError("duplicate action")
    for evidence in result.evidence:
        if evidence.action_key not in actions or evidence.source_key not in keys:
            raise ValueError("unknown evidence reference")
        if evidence.quote not in context.policy.content:
            raise ValueError("quote not found in current content")
    urls = {source.url for source in context.policy.sources}
    for action in result.actions:
        quotes = [item.quote for item in result.evidence if item.action_key == action.action_key]
        if not quotes:
            raise ValueError("action evidence required")
        if action.due_date is not None and not any(
            re.search(rf"(?<!\d){re.escape(action.due_date)}(?!\d)", quote) for quote in quotes
        ):
            raise ValueError("explicit deadline evidence required")
        if action.url is not None and action.url not in urls:
            raise ValueError("action URL must use an input source")
