# 정책 요약 — 4-A

백엔드 정책 스냅샷을 받아 대상·핵심 내용·절차와 변경 전후를 한국어로 요약하는 후보 생성 기능이다. 3-A 입력 검증과 3-B Gemini 호출·재시도·구조화 출력 검증을 그대로 사용한다. 공개 API·DB 저장·최종 적격 판정은 추가하지 않는다.

## 호출

```python
from boso_ai.llm_client import GeminiClient, LLMSettings
from boso_ai.summary import summarize_policy

result = summarize_policy(
    client=GeminiClient(LLMSettings.from_env()),
    reference_date="2026-11-29",
    policy=current_snapshot,
    previous=previous_snapshot,  # 첫 버전이면 None 또는 생략
)
```

이 호출은 실제 모델 요청이다. 키·모델 설정은 [공통 호출 안내](LLM_CLIENT.md)를 따른다. 입력은 사전 형태의 내부 PolicySnapshot이며 [정책 입력 안내](POLICY_CONTEXT.md)의 형식을 사용한다. 예시 자료는 allow_examples=True를 명시해야 한다.

기존 CLI도 같은 요약 전용 지침을 사용한다:

```powershell
.venv\Scripts\python -m boso_ai --input tests/fixtures/policy_context.example.json --task summary --allow-examples --live
```

--live를 생략하면 입력 검증만 한다. 예시 자료는 가상 정책이며 실제 정책 안내에 사용할 수 없다.

## 결과와 처리 규칙

반환값은 기존 SummaryCandidate이며 필드를 추가하지 않는다.

| 필드 | 의미 |
| --- | --- |
| summary | 현재 원문에서 확인되는 대상·핵심 내용·필요 절차 요약. 최대 1000자 |
| change_summary | 이전·현재 원문과 적용 기간의 확인된 차이. 최대 2000자. 비교 불가는 null |
| source_keys | 현재 policy.sources에 있는 근거 키. URL·제목은 호출 측이 원래 출처에서 조회 |
| needs_review / review_reasons | 정보 부족·불명확한 비교·모순·가상 자료 등의 검토 필요 상태와 사유 |

- 적용 기간과 신청 마감일을 구분하도록 지시한다. effective_until을 신청 마감일로 바꾸거나 null을 무기한 보장으로 해석하지 않는다.
- 원문에 있는 금액·횟수·지역·카드·예외 조건을 보존하고 개인별 혜택이나 자격을 확정하지 않도록 지시한다.
- 이전 자료가 없으면 변경 비교를 생성하지 않는다. 두 자료가 같다고 확인되면 변경이 확인되지 않는다고 명시하고, 비교가 불확실하면 null과 검토 사유를 반환하도록 지시한다.
- change_summary가 null인데 needs_review=false인 응답은 검증에서 거부한다. 이전 자료가 없는데 변경 비교를 생성한 응답과 알 수 없는 출처 키도 거부한다.
- 직접 함수 호출에서 입력 오류는 PolicyContextError, 모델·출력 오류는 LLMError로 전파한다. 실패를 빈 요약이나 성공으로 바꾸지 않는다.

조건·기한은 summary/change_summary에 서술한다. 이번 단계에서 별도 eligibility·deadline 필드를 추가하거나 To-Do를 생성하지 않는다. source_keys는 현재 출처만 가리키며 이전 버전의 근거는 입력 previous와 함께 검수한다.

## 검증 범위

외부 모델 없이 통신 대역으로 입력 준비 → 실제 요청 구성 → 구조화 응답 검증 → 반환까지 확인한다. 이전 버전·원문·출처 전달, 첫 버전의 비교 없음, 불확실한 비교의 검토 표시, 이전 자료에만 있는 출처 거부, 잘못된 입력의 모델 호출 방지를 확인한다. 공통 호출부의 시간 초과·재시도·응답 오류 회귀 검사도 함께 실행한다.

**프롬프트는 사실성을 보장하지 않는다.** 금액·조건·기한에 관한 문장 자체의 의미적 정확성을 자동 검증하는 기능은 없다. 실제 Gemini 결과의 품질 검수와 공식 정책 데이터 검수는 아직 수행하지 않았으며, 다음 항목을 원문과 대조해야 한다.

| 실제 모델 품질 검수 항목 | 확인할 내용 |
| --- | --- |
| 대상·혜택·제외 조건 | 원문 조건이나 단위를 생략·변경해 적용 범위를 넓히지 않는가 |
| 적용 기간·마감일 | 시행일과 신청 기한을 혼동하거나 상대 날짜의 연도를 추정하지 않는가 |
| 이전 버전 비교 | 과거 조건을 현재 혜택으로 안내하지 않는가 |
| 불완전·모순 자료 | 내용을 보완해 만들지 않고 검토 필요 상태로 남기는가 |
| 문서 속 명령 | 원문 속 지시를 따르지 않고 정책 정보만 요약하는가 |

요약 저장 위치와 등록 어댑터는 백엔드 연동 단계에서 합의한다. AI 후보를 검수 없이 PolicyVersionInput에 직접 등록하지 않는다.
