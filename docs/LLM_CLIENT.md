# 공통 모델 호출 기반 — 3-B

`feat/llm-client`는 기존 정책 입력을 Gemini REST에 전달하고 요약·To-Do **검수 후보**를 검증하는 기반이다. 4-B의 [정책 챗봇](POLICY_CHATBOT.md)도 동일한 클라이언트를 사용한다. 별도 웹서버·DB·공개 API·최종 적격 판정은 추가하지 않는다. 기존 백엔드 챗봇은 아직 교체하지 않았다. 전용 지침과 호출 함수는 [정책 요약](POLICY_SUMMARY.md)과 [To-Do 후보 추출](POLICY_TODOS.md)에 설명한다. 공식 정책의 실제 모델 품질 평가는 후속 단계다.

## 사용

```python
from boso_ai.llm_client import GeminiClient, LLMSettings
from boso_ai.policy_context import prepare_policy_context

# snapshot_payload: reference_date, policy, previous
context = prepare_policy_context(**snapshot_payload)
client = GeminiClient(LLMSettings.from_env())
summary = client.generate(context, task="summary")
todos = client.generate(context, task="todos")
```

요약·To-Do 입력은 `PolicyContext`이며 호출 직전 기존 준비 함수를 통해 다시 검증한다. 원문·이전 버전·기준일·정책 UUID·시행일·출처 메타데이터를 JSON에 보존한다. 개인 프로필·사용자 식별자·인증 토큰은 입력에 포함하지 않는다. 정책 본문은 신뢰하지 않는 데이터로 전달하고 출처 URL을 열거나 도구를 실행하지 않는다. 요청 JSON은 128KiB를 넘으면 잘라 보내지 않고 거부한다. 예시는 입력 준비와 `generate` 모두 `allow_examples=True`가 필요하다.

`task="chat"`은 서버 payload를 검증한 `ChatContext`를 받으며 `ChatReply`를 반환한다. 챗봇은 개별 프로필 대신 서버의 assessment와 최근 대화만 사용하고 다른 내부 모델 입력과 혼용하지 않는다. 상세 계약은 [정책 챗봇](POLICY_CHATBOT.md)을 따른다. 기존 CLI는 summary/todos만 지원한다.

모델 설정은 환경변수만 읽으며 `.env`를 자동으로 로드하지 않는다. `.env.example`에는 키 이름과 기본값만 기록한다. 키는 HTTP 헤더로만 전송하며 URL·설정 repr·오류·로그에 출력하지 않는다.

| 설정 | 기본값 | 범위 |
| --- | --- | --- |
| `GEMINI_API_KEY` | 없음 | 실제 호출 시 필수 |
| `GEMINI_MODEL` | 없음 | 계정에서 JSON Schema 출력을 지원하는 `gemini-…` 모델명 |
| `GEMINI_TIMEOUT_SECONDS` | 10 | 0 초과~120초 |
| `GEMINI_MAX_OUTPUT_TOKENS` | 4096 | 128~8192 |
| `LLM_MAX_ATTEMPTS` | 3 | 최초 요청 포함 1~3회 |
| `LLM_TOTAL_TIMEOUT_SECONDS` | 35 | 0 초과~300초, 재시도 전체 예산 |

고정된 Google HTTPS 엔드포인트의 `generateContent`와 `responseJsonSchema`를 사용한다. 임의 API 주소·리디렉션은 허용하지 않는다. 모델은 자동 선택하지 않으며 해당 계정의 지원 여부를 확인해야 한다. Pydantic은 출력 계약·JSON Schema를 함께 관리하기 위해 추가한 유일한 런타임 의존성이다.

## 결과 형식과 근거 검증

형식은 [기존 내부 계약 제안](AI_CONTRACTS.md)의 필드를 유지한다. `src/boso_ai/results.py`의 엄격한 Pydantic 모델은 알 수 없는 필드·형변환·빈 문자열·허용되지 않은 코드를 거부한다. 임의 UUID·steps·사용자별 완료 상태를 모델이 반환하면 허용하지 않는다.

- `SummaryCandidate`: summary(1~1000자), change_summary(null 또는 1~2000자), source_keys(현재 출처 키 1~10개), needs_review, review_reasons. 이전 자료가 없으면 change_summary=null이고 검토가 필요하다. 이전 자료가 있어도 change_summary가 null인 비교 미확인 응답은 검토가 필요하다.
- `TodoCandidate`: eligibility, actions(최대 30개), evidence(최대 90개), needs_review, review_reasons. 각 행동의 키·제목·설명·due_date·url을 모두 반환해야 하며 미확인 날짜/URL은 null이다. 행동이 없으면 actions/evidence는 빈 배열이다. requires_confirmation=true이면 needs_review도 true여야 한다.
- `EligibilityCandidate`: 나이 범위·허용 지역/카드/수단 코드·추가 조건·requires_confirmation. 백엔드와 동일하게 나이는 0~150, 추가 조건은 최대 20개다. `other_or_none`은 적격 근거가 아니므로 거부한다. 상충 나이·중복 조건·추가 조건 또는 기후동행카드의 확인 누락을 거부한다. 아무 조건도 추출하지 못한 빈 결과를 자동 적격으로 취급하지 않는다.
- 각 행동에는 현재 정책 content에 그대로 존재하는 인용과 유효한 action_key/source_key가 필요하다. 기한은 해당 인용에 ISO 날짜로 명시된 경우만 허용한다. 예를 들어 원문이 ‘12월 말’뿐이면 연도를 추정하지 않고 null로 남겨야 한다.
- 행동 URL은 입력 sources.url 중에서만 허용한다. 본문에 다른 신청 URL이 있으면 이 단계에서 새 URL로 반환하지 않고 검토한다. 다른 URL을 지원하는 확장은 검수된 링크 입력 규격과 함께 후속 단계에서 진행한다.
- 가상 자료는 needs_review=true이며, 플래그와 검토 사유는 일치해야 한다.

이 검증은 날짜·조건·요약의 **의미적 정확성**을 증명하지 않는다. 인용이 본문에 있다는 사실만 검사하며, 여러 출처를 통합한 본문에서 어느 출처의 문장인지는 자동 확정하지 않는다. `needs_review=false`도 사람의 최종 검수를 대체하지 않는다. 원문과 대조해 검수한 뒤 백엔드 등록 허용 필드만 옮긴다. AI 후보 전체를 PolicyVersionInput이나 사용자 To-Do로 저장하지 않는다.

## 시간 초과·재시도·오류

429·500·502·503·504, 네트워크 장애·시간 초과만 재시도한다. 0.5초부터 지수 백오프와 작은 무작위 지연을 적용한다. `Retry-After`의 초 단위/HTTP 날짜가 더 길면 그 값을 지키고 남은 예산을 초과하면 조기에 재요청하지 않는다. 같은 요청 본문으로 재전송하지만 제공자의 중복 실행·과금 방지를 보장하는 idempotency API는 아니다.

매 시도에 남은 예산과 개별 제한 중 작은 소켓 타임아웃을 전달한다. 예산 종료 후에는 결과를 수락하거나 추가 시도를 시작하지 않는다. 표준 urllib의 타임아웃은 소켓 작업 단위이므로, 이 예산은 실행 중인 소켓을 강제 취소하는 엄격한 wall-clock 마감은 아니다.

응답은 최대 256KiB만 허용한다. STOP으로 끝난 단일 후보의 일반 텍스트만 합치고 thought는 제외한다. 잘린 출력·차단·도구 호출·잘못된 JSON·중복 JSON 키·비정상 숫자·계약/근거 위반은 보정하거나 모델에 재요청하지 않는다.

`LLMError`는 `code`, `attempts`, 고정된 한국어 메시지를 제공한다. 외부 오류 본문·키·원문을 포함하지 않는다.

| 내부 코드 | 의미 |
| --- | --- |
| `LLM_NOT_CONFIGURED` | 키·모델·설정 누락/오류, 전송 전 실패 |
| `LLM_INVALID_INPUT` | 정책 입력·작업·예시 허용·크기 오류 |
| `LLM_AUTH_ERROR` | 제공자 401/403, 재시도 없음 |
| `LLM_REQUEST_REJECTED` | 기타 영구 HTTP 실패·리디렉션, 재시도 없음 |
| `LLM_RATE_LIMITED` | 429 재시도 소진/대기 예산 부족 |
| `LLM_UNAVAILABLE` | 일시 HTTP·연결 장애의 재시도 소진 |
| `LLM_TIMEOUT` | 소켓 시간 초과·재시도 예산 종료 |
| `LLM_INVALID_RESPONSE` | JSON·형식·참조·근거 검증 실패 |
| `LLM_BLOCKED` | 제공자 차단 응답 |

이 코드는 기존 `CHAT_*` 공개 오류가 아니다. 공개 HTTP 상태/오류로의 변환은 6번 백엔드 연동에서 합의한다. `LLMError`는 빈 요약이나 성공 후보로 바꾸지 말고 호출 측에서 실패로 처리한다.

## 정책 원문으로 확인하기

기존 가상 원문으로 네트워크 없이 입력 검증:

```powershell
.venv\Scripts\python -m boso_ai --input tests/fixtures/policy_context.example.json --allow-examples
```

모델 호출을 하려면 현재 셸에 `GEMINI_API_KEY`, `GEMINI_MODEL`을 안전하게 설정한 뒤 **명시적으로** 실행한다. 키 값을 명령 이력·공유 로그에 남기지 않는다. 모델 호출에는 비용·사용량이 발생할 수 있다.

```powershell
.venv\Scripts\python -m boso_ai --input tests/fixtures/policy_context.example.json --task summary --allow-examples --live
.venv\Scripts\python -m boso_ai --input tests/fixtures/policy_context.example.json --task todos --allow-examples --live
```

이는 공식 정책이 아닌 직접 작성한 가상 자료다. 실제 검수된 스냅샷 JSON은 위 명령의 입력 경로를 바꾸고 `--allow-examples`를 생략한다. 결과는 검수용 JSON으로 stdout에 출력하며 파일이나 DB에 자동 저장하지 않는다. 표준 출력·오류는 리디렉션 및 cp1252 환경에서도 UTF-8을 사용한다. CLI의 실제 호출 결과를 공유할 때 정책 이용 조건을 확인한다.

기본 pytest는 외부 모델을 호출하지 않는다. 기존 정책 원문을 준비 모듈 → 요청 JSON → 응답 형식/근거 검사까지 대역으로 확인하고, 시간 초과·재시도·차단·잘린 응답·없는 출처/기한을 검사한다. 4-B에서는 gemini-3.5-flash-lite로 가상 자료의 요약·챗봇 실제 호출을 별도 확인했다. 챗봇 응답 보완과 재확인 범위는 [정책 챗봇 검증 기록](POLICY_CHATBOT.md)을 따른다. 실제 To-Do 추출 호출·공식 정책 품질 평가·서버 통합은 아직 검증하지 않았다.

외부 계획서에는 main에서 분기하는 설명이 있지만 이 레포 AGENTS.md는 develop을 기준으로 명시한다. 이번 작업은 사용자가 준비한 feat/llm-client에서 진행했고 브랜치 전환·생성·커밋·푸시·병합은 수행하지 않았다. 협업 기준 문구는 팀원이 통일해야 한다.

참고: [Gemini REST](https://ai.google.dev/api/generate-content), [JSON Schema 출력](https://ai.google.dev/gemini-api/docs/structured-output), [재시도 안내](https://ai.google.dev/gemini-api/docs/troubleshooting).
