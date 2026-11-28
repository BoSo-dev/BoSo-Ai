# To-Do 후보 추출 — 5번

정책 원문에서 공통 대상 조건과 해야 할 일·기한·절차·공식 출처 후보를 추출한다. 3-A 입력 검증과 3-B 공통 Gemini 호출·재시도·결과 검증을 사용한다. 개인별 최종 적용 판단·저장·중복 관리·완료 처리는 백엔드 책임이다.

## 사용

```python
from boso_ai.llm_client import GeminiClient, LLMSettings
from boso_ai.todos import extract_policy_todos

result = extract_policy_todos(
    client=GeminiClient(LLMSettings.from_env()),
    reference_date="2026-11-29",
    policy=current_snapshot,
    previous=previous_snapshot,  # 없으면 None 또는 생략
)
```

이 함수는 실제 모델을 호출한다. 입력은 내부 PolicySnapshot을 사전으로 변환한 값이며 [정책 입력 안내](POLICY_CONTEXT.md)를 따른다. 가상 자료는 allow_examples=True가 필요하다. 입력 오류는 PolicyContextError, 모델·응답 오류는 LLMError로 전달하며 빈 성공으로 바꾸지 않는다.

기존 CLI도 To-Do 전용 지침을 사용한다. --live가 없으면 입력 검증만 한다.

```powershell
.venv\Scripts\python -m boso_ai --input tests/fixtures/policy_context.example.json --task todos --allow-examples --live
```

키·모델 설정과 재시도 제한은 [공통 호출 안내](LLM_CLIENT.md)를 따른다. 새 의존성·공개 API·웹서버·DB 접근은 추가하지 않는다.

## 결과와 검증

기존 TodoCandidate의 다섯 필드를 유지한다.

| 필드 | 내용과 규칙 |
| --- | --- |
| eligibility | 백엔드 정책 단위 대상 조건. 같은 필드 값은 OR, 서로 다른 필드는 AND. 표현 불가 조건은 additional_requirements와 requires_confirmation=true로 보존 |
| actions | action_key, title, description, due_date, url. 원문에 확인되는 행동만 후보로 제안 |
| evidence | 행동 키·현재 출처 키·현재 본문에 그대로 있는 인용. 모든 행동에 근거 필요 |
| needs_review / review_reasons | 가상 자료·조건 불명확·복잡한 대상·모호한 기한 등을 검토 필요로 반환 |

- requires_confirmation=true인데 needs_review=false인 후보는 거부한다.
- 해야 할 일이 없는 경우 actions와 evidence를 빈 배열로 반환할 수 있다. 원문 부족으로 판단할 수 없는 경우에는 검토 사유를 함께 남기도록 지시한다.
- 기한은 근거 인용에 온전한 YYYY-MM-DD가 있을 때만 허용한다. 긴 숫자의 일부·추정 연도·이전 자료의 날짜는 근거가 아니다. 적용 기간도 신청 마감일로 변환하지 않도록 지시한다.
- description에 원문 절차를 표현한다. steps·개인별 ID·완료 상태를 모델 결과에 추가하지 않는다.
- URL은 현재 입력 sources의 URL만 허용한다. 임의의 신청 URL이나 이전 출처를 생성하지 않는다.
- action_key는 제안 키이며 저장 전에 기존 행동과 대응시켜 확정한다. 이 함수는 반복 호출의 동일 키·개인별 중복 방지를 보장하지 않는다.
- 행동별 대상이 다르거나 기존 스키마로 표현할 수 없는 예외는 임의의 공통 조건으로 단순화하지 않도록 지시한다. 현재 백엔드는 정책별 조건을 판단하므로 등록 전에 별도 검수가 필요하다.

## 검증 범위와 한계

가상 자료와 통신 대역으로 입력→요청→후보 검증을 확인한다. 첫 버전의 추출, 행동 없음, 조건 확인과 검토 표시 일치, 정확한 날짜 토큰, 이전 자료만의 근거 거부, 입력 오류 시 호출 방지를 검증한다. 기존 호출부의 잘못된 URL·출처·중복 행동·허용 조건 및 요약·챗봇 테스트도 함께 실행한다.

이 검증은 인용·형식·일부 상태의 일관성을 확인할 뿐 **조건·기한·절차의 의미적 사실성을 보장하지 않는다.** 인용 속 날짜가 실제로 해당 행동의 마감일인지, 인용이 선택한 출처에 속하는지는 사람이 확인해야 한다. 실제 공식 정책 검수·Gemini 추출 품질·반복 호출 키 안정성·백엔드 실행 연동은 아직 검증하지 않았다.

AI 후보는 등록 파일이나 사용자 To-Do가 아니다. 6번의 [백엔드 연동](BACKEND_INTEGRATION.md)은 요약·추출 결과와 원문·출처를 PolicyAnalysis로 함께 반환한다. 검수 후 백엔드 허용 필드만 등록 경로로 옮겨야 하며 실제 서버 적용과 운영 검수 경로는 후속 작업이다.
