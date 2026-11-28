"""정책 원문에서 검수용 조건·행동 후보를 추출하는 진입점."""

from collections.abc import Mapping
from datetime import date
from typing import cast

from boso_ai.llm_client import GeminiClient
from boso_ai.policy_context import prepare_policy_context
from boso_ai.results import TodoCandidate


def extract_policy_todos(
    *,
    client: GeminiClient,
    reference_date: date | str,
    policy: Mapping,
    previous: Mapping | None = None,
    allow_examples: bool = False,
) -> TodoCandidate:
    """후보만 반환한다. 사용자별 판정·저장·완료 상태는 백엔드 책임이다.

    입력 오류는 PolicyContextError, 모델·응답 오류는 LLMError로 전달한다.
    """
    context = prepare_policy_context(
        reference_date=reference_date,
        policy=policy,
        previous=previous,
        allow_examples=allow_examples,
    )
    return cast(
        TodoCandidate, client.generate(context, task="todos", allow_examples=allow_examples)
    )
