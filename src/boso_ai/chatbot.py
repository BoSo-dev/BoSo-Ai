"""정책 상담 모듈 진입점. 서버의 검색·권한·저장 경계를 유지한다."""

from collections.abc import Mapping
from typing import cast

from boso_ai.chat_context import prepare_chat_context
from boso_ai.llm_client import GeminiClient
from boso_ai.results import ChatReply


def answer_policy_question(*, client: GeminiClient, payload: Mapping) -> ChatReply:
    """서버가 구성한 질문·최근 대화·정책 판정을 공통 호출부에 전달한다.

    입력 오류는 ChatContextError, 모델·응답 오류는 LLMError로 전파한다.
    """
    context = prepare_chat_context(payload)
    return cast(ChatReply, client.generate(context, task="chat"))
