"""백엔드 정책 스냅샷으로 정책 요약 후보를 생성하는 진입점."""

from collections.abc import Mapping
from datetime import date
from typing import cast

from boso_ai.llm_client import GeminiClient
from boso_ai.policy_context import prepare_policy_context
from boso_ai.results import SummaryCandidate


def summarize_policy(
    *,
    client: GeminiClient,
    reference_date: date | str,
    policy: Mapping,
    previous: Mapping | None = None,
    allow_examples: bool = False,
) -> SummaryCandidate:
    """입력 검증 후 공통 호출을 재사용한다. 저장·자격 판정은 수행하지 않는다.

    입력 오류는 PolicyContextError, 모델 호출·결과 오류는 LLMError로 전달한다.
    """
    context = prepare_policy_context(
        reference_date=reference_date,
        policy=policy,
        previous=previous,
        allow_examples=allow_examples,
    )
    return cast(
        SummaryCandidate, client.generate(context, task="summary", allow_examples=allow_examples)
    )
