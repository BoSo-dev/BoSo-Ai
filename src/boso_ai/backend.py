"""프레임워크에 의존하지 않는 백엔드 연동 경계. 저장·등록은 수행하지 않는다."""

from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import date

from pydantic import SecretStr

from boso_ai.chat_context import ChatContextError
from boso_ai.chatbot import answer_policy_question
from boso_ai.collected_analysis import (
    CollectedPolicyAnalysis as CollectedPolicyAnalysis,
)
from boso_ai.collected_analysis import (
    analyze_collected_policy as analyze_collected_policy,
)
from boso_ai.llm_client import GeminiClient, LLMError, LLMSettings
from boso_ai.policy_context import PolicyContext, prepare_policy_context
from boso_ai.results import CandidateModel, ChatReply, SummaryCandidate, TodoCandidate
from boso_ai.summary import summarize_policy
from boso_ai.todos import extract_policy_todos


class PolicyAnalysis(CandidateModel):
    """버전·출처·원문과 검수 후보를 함께 보존한다. PolicyVersionInput이 아니다."""

    context: PolicyContext
    summary: SummaryCandidate
    todos: TodoCandidate


def analyze_policy(
    *,
    client: GeminiClient,
    reference_date: date | str,
    policy: Mapping,
    previous: Mapping | None = None,
    allow_examples: bool = False,
) -> PolicyAnalysis:
    """동일 스냅샷의 요약·추출을 호출한다. 일부 성공을 완성 결과로 반환하지 않는다."""
    context = prepare_policy_context(
        reference_date=reference_date,
        policy=policy,
        previous=previous,
        allow_examples=allow_examples,
    )
    # 호출 중 원래 사전이 변경되어도 두 작업은 같은 검증된 버전을 사용한다.
    snapshot = asdict(context)
    summary = summarize_policy(client=client, **snapshot, allow_examples=allow_examples)
    todos = extract_policy_todos(client=client, **snapshot, allow_examples=allow_examples)
    return PolicyAnalysis(context=context, summary=summary, todos=todos)


class BackendChatError(Exception):
    """서버 AppError와 같은 생성 인자. 기본값은 HTTP 처리기에 자동 등록되지 않는다."""

    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.code = code
        self.message = message
        self.details = None
        super().__init__(message)


def _chat_error(code: str) -> tuple[int, str, str]:
    if code == "LLM_NOT_CONFIGURED":
        return 503, "CHAT_NOT_CONFIGURED", "상담 기능 설정을 확인해주세요."
    if code == "LLM_RATE_LIMITED":
        return 503, "CHAT_PROVIDER_RATE_LIMITED", "상담 서비스에 잠시 후 다시 요청해주세요."
    if code in {"LLM_INVALID_RESPONSE", "LLM_BLOCKED"}:
        return 502, "CHAT_PROVIDER_INVALID_RESPONSE", "상담 응답을 확인할 수 없습니다."
    return 503, "CHAT_PROVIDER_UNAVAILABLE", "상담 서비스에 잠시 후 다시 요청해주세요."


def chat_settings(settings) -> LLMSettings:
    """기존 ChatSettings의 값만 사용한다. AI 레포의 .env나 프로세스 기본값과 혼합하지 않는다."""
    try:
        key = settings.gemini_api_key
        if isinstance(key, SecretStr):
            key = key.get_secret_value()
        return LLMSettings(
            api_key=key,
            model=settings.gemini_model,
            timeout_seconds=settings.gemini_timeout_seconds,
            total_timeout_seconds=settings.gemini_timeout_seconds,
            max_output_tokens=settings.gemini_max_output_tokens,
            # 서버는 DB 잠금 안에서 동기 호출한다. 기존과 같이 한 번만 요청한다.
            max_attempts=1,
        )
    except (AttributeError, TypeError, ValueError):
        raise LLMError("LLM_NOT_CONFIGURED") from None


def generate_chat_reply(
    settings,
    payload: Mapping,
    *,
    error_factory: Callable[[int, str, str], Exception] = BackendChatError,
) -> ChatReply:
    """서버 client.generate(settings, payload)의 교체 지점. 기존 호출을 추가 실행하지 않는다.

    실제 서버에서는 error_factory=AppError로 호출해 기존 공통 HTTP 처리기에 연결한다.
    """
    try:
        client = GeminiClient(chat_settings(settings))
        return answer_policy_question(client=client, payload=payload)
    except (LLMError, ChatContextError) as error:
        code = error.code if isinstance(error, LLMError) else "LLM_INVALID_INPUT"
        raise error_factory(*_chat_error(code)) from None
