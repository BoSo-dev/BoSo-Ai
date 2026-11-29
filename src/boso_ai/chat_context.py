"""서버가 선택·판정한 챗봇 입력과 답변 근거를 검증한다."""

import re
from collections.abc import Mapping
from datetime import date
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, ValidationError, model_validator

from boso_ai.results import CandidateModel, ChatReply, Key, Text, VersionId

FALLBACK = (
    "확인된 정책 근거가 부족합니다. 정책 이름이나 필요한 조건을 구체적으로 알려주세요. "
    "최신 내용은 공식 안내에서 확인해주세요."
)


class ChatContextError(ValueError):
    """입력 값·질문·대화·사용자 조건을 노출하지 않는 내부 오류."""


def _iso_day(value):
    if type(value) is date:
        return value.isoformat()
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        date.fromisoformat(value)
        return value
    raise ValueError("ISO date required")


IsoDay = Annotated[str, BeforeValidator(_iso_day)]


class ChatHistory(CandidateModel):
    question: Annotated[Text, Field(max_length=2000)]
    answer: Annotated[Text, Field(max_length=4000)]


class ChatAssessment(CandidateModel):
    state: Literal["eligible", "not_eligible", "unknown"]
    reasons: list[Text]


class ChatAction(CandidateModel):
    title: Annotated[Text, Field(max_length=200)]
    description: Text
    due_date: IsoDay | None


class ChatPolicy(CandidateModel):
    version_id: VersionId
    title: Annotated[Text, Field(max_length=200)]
    summary: Annotated[Text, Field(max_length=1000)]
    content: Text
    state: Literal["active", "ended", "expired", "superseded"]
    effective_from: IsoDay
    effective_until: IsoDay | None
    assessment: ChatAssessment
    actions: list[ChatAction] = Field(max_length=10)
    source_keys: list[Key] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def consistent_policy(self):
        if self.effective_until is not None and self.effective_until < self.effective_from:
            raise ValueError("invalid effective period")
        if len(self.source_keys) != len(set(self.source_keys)):
            raise ValueError("duplicate source key")
        if self.state != "active" and self.assessment.state != "not_eligible":
            raise ValueError("inactive policy assessment must be not_eligible")
        return self


class ChatContext(CandidateModel):
    question: Annotated[Text, Field(max_length=2000)]
    conversation: list[ChatHistory] = Field(max_length=3)
    policies: list[ChatPolicy] = Field(max_length=5)

    @model_validator(mode="after")
    def unique_versions(self):
        versions = [policy.version_id for policy in self.policies]
        if len(versions) != len(set(versions)):
            raise ValueError("duplicate policy version")
        return self


def prepare_chat_context(payload: Mapping) -> ChatContext:
    """기존 서버 모델 입력만 받는다. 정책 검색·자격 판정·데이터 보완은 하지 않는다."""
    try:
        if not isinstance(payload, Mapping):
            raise ValueError("mapping required")
        return ChatContext.model_validate(dict(payload))
    except (ValidationError, ValueError, TypeError, RecursionError):
        raise ChatContextError("chat: invalid input structure") from None


def ground_chat_reply(reply: ChatReply, context: ChatContext) -> ChatReply:
    """서버와 같이 미허용 참조는 고정 안내로 바꾸고 unknown을 보존한다."""
    allowed = {
        (policy.version_id, key) for policy in context.policies for key in policy.source_keys
    }
    if not reply.references or any(
        (ref.version_id, ref.source_key) not in allowed for ref in reply.references
    ):
        return ChatReply(answer=FALLBACK, references=[], needs_more_info=True)
    if any(policy.assessment.state == "unknown" for policy in context.policies):
        return reply.model_copy(update={"needs_more_info": True})
    return reply
