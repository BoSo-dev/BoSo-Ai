# BoSo AI 연동 명세 초안

상태: **팀 검토 전 초안**. 기존 백엔드 계약을 기준으로 AI 기능을 구현한다. 아래의 기존 구현과 신규 제안을 구분하며, 이 문서만으로 서버 API가 추가되거나 변경되지는 않는다.

## 1. 기준과 책임

검토한 develop 커밋: 백엔드 `56776dcddaab51ec58b63c56f929f4c34a68187a`, 프론트엔드 `ba5c8a76d3a6cb73d581530da91e68526ef19d9e`.

| 영역 | 기존 구현 / AI 레포 작업 방향 |
| --- | --- |
| 정책 | 백엔드의 정책·버전·출처 스키마를 재사용한다. AI는 요약·변경 요약·조건·행동 후보를 제안한다. |
| 개인화 | 백엔드가 프로필과 정책 조건으로 eligible / not_eligible / unknown을 판정한다. AI가 최종 판정을 대체하지 않는다. |
| To-Do | 백엔드가 검수된 정책 actions로 생성·중복 방지·완료·보관을 처리한다. AI 결과를 사용자 할 일로 바로 저장하지 않는다. |
| 챗봇 | 백엔드에 Gemini 호출·프롬프트·출처 검증이 이미 있다. 새 호출부를 병렬로 만들지 않고 기존 구현 개선 또는 분리 범위를 합의한다. |
| 프론트 | 기존 공개 API를 유지한다. AI 내부 결과를 직접 받는 새 응답 형식으로 변경하지 않는다. |

AI 레포는 Python 패키지로 개발한다. 6번에서 같은 서버 프로세스의 패키지 호출 어댑터와 서버 교체 검토 코드를 준비했으며 [백엔드 연동](BACKEND_INTEGRATION.md)에 적용 경계와 검증을 기록한다. 기존 FastAPI 서버 외에 별도 서버를 만들지 않는다. 요약·추출·챗봇은 공통 Gemini 호출을 사용하며 모델명은 환경 설정으로 선택한다. 운영 서버의 패키지 버전 고정·설치·호출 교체는 아직 적용하지 않았다.

## 2. 기존 데이터 형식

### 정책

기준: [정책 스키마](https://github.com/BoSo-dev/BoSo-server/blob/56776dcddaab51ec58b63c56f929f4c34a68187a/app/modules/policies/schemas.py).

| 필드 | 기존 형식과 용도 |
| --- | --- |
| policy_id / version_id | 조회·저장된 정책과 버전의 UUID. 모델이 생성하지 않는다. |
| policy_key / version | 등록용 문자열 키 / 1 이상 정수 버전. 기존 버전은 불변이며 새 버전으로 등록한다. |
| title / content | 제목 / 정책 내용. 초안의 body 대신 content를 사용한다. |
| summary / change_summary | 요약 최대 1000자 / 변경 요약 최대 2000자 |
| effective_from / effective_until | 적용 시작일 / 종료일 또는 null. 시작일은 등록 시 필수다. |
| eligibility | 아래 EligibilityRules 형식 |
| sources | source_key, kind, url, title, external_id, checked_on, usage_note, reuse_confirmed |
| actions | action_key, title, description, due_date, url. 조회 시 id UUID가 추가된다. |

날짜는 YYYY-MM-DD, 시각은 시간대를 포함한 ISO 8601을 사용한다. sources는 배열이며 단일 source_url로 축소하지 않는다. source_key는 입력에서 받은 키를 유지한다. URL은 기존 서버 검증에 맞는 HTTPS 주소를 사용하며 모델이 새로 만들지 않는다.

정책 등록에는 category, lifecycle, reviewed_on, reviewed_by, is_example 등 추가 필드가 필요하다. 검수일·검수 담당 표기·이용 허용 확인은 모델이 대신 확정하지 않는다. reviewed_by는 실명 대신 팀원 또는 역할로 기록한다. AI 후보 JSON은 완전한 PolicyVersionInput 또는 등록 파일이 아니다.

### 사용자 조건과 EligibilityRules

기준: [프로필](https://github.com/BoSo-dev/BoSo-server/blob/56776dcddaab51ec58b63c56f929f4c34a68187a/app/modules/users/schemas.py), [허용 코드](https://github.com/BoSo-dev/BoSo-server/blob/56776dcddaab51ec58b63c56f929f4c34a68187a/app/modules/users/constants.py), [판정 구현](https://github.com/BoSo-dev/BoSo-server/blob/56776dcddaab51ec58b63c56f929f4c34a68187a/app/modules/todos/eligibility.py).

| 구분 | 필드·값 |
| --- | --- |
| 프로필 | reference_date, age, region_code, transport_cards, transport_modes, is_complete, missing_fields |
| 카드 코드 | k_pass, climate_card, other_or_none |
| 이동 수단 | bus, subway |
| 지역 코드 | seoul, busan, daegu, incheon, gwangju, daejeon, ulsan, sejong, gyeonggi, gangwon, chungbuk, chungnam, jeonbuk, jeonnam, gyeongbuk, gyeongnam, jeju |
| 정책 조건 | age_min, age_max, region_codes, transport_cards, transport_modes, additional_requirements, requires_confirmation |

같은 필드의 여러 허용 값은 하나라도 일치하면 된다(OR). 나이·지역·카드 등 서로 다른 필드는 모두 충족해야 한다(AND). additional_requirements가 있거나 requires_confirmation이 true면 자동 적격으로 확정하지 않는다. other_or_none은 적격 근거로 사용할 수 없으며, climate_card 조건은 기존 서버가 추가 확인을 요구한다.

프로필의 카드·수단은 배열이며 빈 배열의 의미는 서버 판정을 따른다. AI 레포가 임의로 null 배열 규칙을 추가하지 않는다. 정책 조건의 빈 배열은 해당 필드로 제한하지 않는다는 뜻이므로, 추출 실패를 빈 배열과 requires_confirmation=false로 표현하면 안 된다.

사용자 ID·이메일·생년월일 원문·인증 토큰을 모델에 전달하지 않는다. 요약·행동 추출에는 개인 프로필이 필요하지 않으며, 챗봇은 현재 서버가 계산한 assessment를 전달한다.

## 3. 정책 요약·To-Do 추출의 신규 내부 계약 제안

이 절은 **검수용 AI 내부 계약**이다. 3-B에서 요약·To-Do 후보 모델과 공통 호출 검증을
구현했으며 [호출 안내](LLM_CLIENT.md)에 추가 제약·설정·오류를 기록한다.
4-A의 [정책 요약](POLICY_SUMMARY.md)에서 요약 전용 지침과 호출 함수를 추가한다.
5번의 [To-Do 후보 추출](POLICY_TODOS.md)에서 추출 전용 지침과 호출 함수를 추가한다.
공식 정책의 실제 모델 품질 평가와 백엔드 연결은 후속 단계다. 기존 공개 API나 정책 등록 형식을 바꾸지 않는다.

입력은 reference_date, policy, previous다. policy는 백엔드에서 제공한 content·sources·버전 식별 정보를 사용하고, 이전 자료가 없으면 previous는 null이다. 검수 전 원문을 처리하는 경우 정책 입력 준비 단계에서 별도 입력 어댑터를 합의한다. 없는 UUID나 시행일을 만들지 않는다.

요약 후보 예시 — 가상 정책이며 실제 안내에 사용하지 않는다:

```json
{
  "summary": "샘플 카드 이용자는 안내 기간에 재등록해야 합니다.",
  "change_summary": null,
  "source_keys": ["sample_notice"],
  "needs_review": true,
  "review_reasons": ["이전 자료가 없어 변경 전후를 확인할 수 없습니다."]
}
```

source_keys는 입력 sources에 실제 존재하는 키만 사용한다. previous가 없으면 변경 전후를 추정하지 않는다. null인 change_summary는 기존 등록 스키마에 직접 넣을 수 없으므로 검수 단계에서 최초 등록 설명 등 실제 확인 가능한 값으로 확정한다. 시행일도 원문에서 확인되지 않으면 등록을 보류한다.

조건·행동 후보 예시:

```json
{
  "eligibility": {
    "age_min": null,
    "age_max": null,
    "region_codes": [],
    "transport_cards": ["k_pass"],
    "transport_modes": [],
    "additional_requirements": [],
    "requires_confirmation": true
  },
  "actions": [{
    "action_key": "reregister",
    "title": "샘플 카드 재등록 확인",
    "description": "공식 안내의 재등록 절차를 확인하세요.",
    "due_date": null,
    "url": null
  }],
  "evidence": [{
    "action_key": "reregister",
    "source_key": "sample_notice",
    "quote": "이용자는 재등록 절차를 확인해야 합니다."
  }],
  "needs_review": true,
  "review_reasons": ["샘플 자료이므로 등록 전 조건과 절차를 검수해야 합니다."]
}
```

- 원문에 없는 기한·URL·조건을 생성하지 않는다. 후보의 근거 인용은 실제 입력 본문에서 확인해야 한다.
- 기존 조건 형식으로 표현할 수 없는 조건은 additional_requirements와 검토 사유에 보존한다.
- 행동이 없다는 것이 확인되면 actions는 빈 배열이다. 불완전한 원문이면 needs_review도 true로 반환한다.
- action_key는 영문 소문자로 시작하는 1~64자 키다. 서버가 검증하고 기존 행동과 대응시킨다. 모델 출력이 매번 달라져 중복 할 일이 생기지 않도록 등록 전에 키를 확정한다.
- 사용자 To-Do는 policy_id + action_key로 중복을 관리하며 정책 버전만 바뀌었다고 새 행동으로 취급하지 않는다. 기존 완료 상태 유지 정책은 서버 구현을 따른다.
- steps 배열은 현재 서버 계약에 없다. 절차 안내는 description에 표현하고 단계별 기능이 필요할 때만 추가 합의한다.
- evidence, source_keys, needs_review, review_reasons는 검수용 AI 내부 정보다. 기존 엄격한 등록 모델에 그대로 전달하지 않고 검수 후 허용된 필드만 옮긴다.

## 4. 기존 챗봇 계약 유지

4-B에서 이 계약의 `ChatContext`, `ChatReply`, `answer_policy_question`을 AI 패키지에
구현했다. [정책 챗봇 안내](POLICY_CHATBOT.md)의 입력·근거 검증과 고정 안내 규칙을
사용하며, 기존 서버 호출의 실제 교체와 공개 오류 매핑은 6번 연동 작업이다.

기준: [챗봇 스키마](https://github.com/BoSo-dev/BoSo-server/blob/56776dcddaab51ec58b63c56f929f4c34a68187a/app/modules/chat/schemas.py), [처리 흐름](https://github.com/BoSo-dev/BoSo-server/blob/56776dcddaab51ec58b63c56f929f4c34a68187a/app/modules/chat/service.py).

### 프론트 → 백엔드

POST /api/v1/chat/conversations/{id}/messages

```json
{
  "request_id": "00000000-0000-4000-8000-000000000001",
  "question": "이 정책에서 어떤 절차를 확인해야 하나요?",
  "policy_ids": []
}
```

question은 1~2000자, policy_ids는 UUID 최대 5개다. request_id는 재전송 중복 방지용 UUID다. 대화 이력·사용자 조건·정책 본문을 프론트가 임의로 전달하지 않는다.

### 백엔드 → 모델

기존 payload를 유지한다:

- question: 질문
- conversation: 최근 최대 3개 질문·답변 쌍(question, answer)
- policies: 최대 5개 정책의 version_id, title, summary, content, state, effective_from, effective_until, assessment, actions, source_keys
- assessment: 서버가 계산한 state와 reasons. 모델은 이 판정을 바꾸지 않는다.
- actions: title, description, due_date

모델 출력 예시:

```json
{
  "answer": "제공된 안내에서 필요한 절차를 확인해 주세요.",
  "references": [{
    "version_id": "00000000-0000-4000-8000-000000000002",
    "source_key": "sample_notice"
  }],
  "needs_more_info": false
}
```

answer는 최대 4000자, references는 최대 10개다. version_id와 source_key는 실제 전달된 근거만 사용한다. URL을 모델 출력에 추가하지 않는다. 정보가 부족하면 answer 안에서 필요한 정보를 질문하고 needs_more_info를 true로 반환한다. 별도 clarifying_question 필드는 추가하지 않는다.

서버는 허용된 근거가 없거나 잘못된 참조가 있으면 고정 안내로 대체한다. 따라서 출처 없는 추가 질문을 모델이 반환해도 그대로 표시된다고 보장하지 않는다. 이 동작을 바꾸려면 백엔드와 별도 합의한다.

### 백엔드 → 프론트

기존 TurnItem을 그대로 반환한다: id, request_id, turn_number, question, answer, sources, needs_more_info, external_used, created_at, related_todos.

sources 항목은 policy_id, version_id, source_key, title, url이다. URL과 관련 할 일은 서버가 DB에서 구성한다. 모델의 references를 그대로 화면 응답으로 사용하지 않는다. related_todos도 서버가 현재 사용자의 저장된 할 일에서 조회한다.

## 5. 오류 처리

공개 API 응답을 data/error로 감싸지 않는다. HTTP 실패 시 기존 서버의 다음 형식을 유지한다.

```json
{
  "code": "CHAT_PROVIDER_UNAVAILABLE",
  "message": "상담 서비스에 잠시 후 다시 요청해주세요.",
  "details": null,
  "request_id": "sample-http-trace"
}
```

위 request_id는 HTTP 추적 ID이며 메시지 본문의 재전송용 UUID와 혼동하지 않는다.

| 기존 코드 | HTTP 상태 / 의미 |
| --- | --- |
| VALIDATION_ERROR | 422 / 공개 API 입력 검증 실패 |
| CHAT_NOT_CONFIGURED | 503 / Gemini 설정 누락 |
| CHAT_RATE_LIMITED | 429 / 사용자 호출 제한 |
| CHAT_PROVIDER_RATE_LIMITED | 503 / 제공자 호출 제한 |
| CHAT_PROVIDER_UNAVAILABLE | 503 / 시간 초과·일시적 장애 |
| CHAT_PROVIDER_INVALID_RESPONSE | 502 / 잘못된 모델 응답 |
| CHAT_REQUEST_CONFLICT | 409 / 같은 요청 ID로 다른 본문 전송 |

요약·추출 내부 실패는 3-B의 `LLMError(code, attempts)`로 표현한다.
`LLM_*`는 내부 코드다. 6번의 generate_chat_reply는 기존 CHAT_* 공개 오류로 변환하며 실제 서버에서는 AppError 팩토리를 전달한다. 요약·추출의 새 HTTP API는 추가하지 않는다.
비밀 값이나 외부 응답 원문을 오류에 노출하지 않는다.

## 6. 연결 상태와 남은 합의

- 프론트의 챗봇·To-Do는 기존 공개 API 호출 코드가 있다. 정책 화면은 검토한 커밋에서 demo 전용이며 live API 연결은 별도 작업이다.
- 정책 화면의 ai_summary는 시연 필드다. 백엔드 정책 스키마에는 별도 AI 요약 필드가 없으므로 summary 활용 또는 별도 저장·조회 방식을 합의해야 한다.
- 6번에서 PolicyAnalysis 검수 자료와 기존 챗봇 호출의 교체 코드를 준비했다. 실제 서버 스키마·서비스·HTTP 흐름은 대역 모델과 임시 SQLite로 검증했으며, 서버 파일은 수정하지 않았다.
- 팀원이 후속 적용할 항목: AI 패키지 버전 고정·배포 설치, 서버 호출부 교체, 검수·등록 운영 경로, 요약 저장/노출 정책.
- 현재 백엔드는 정책별 eligibility를 판정한다. 행동마다 대상 조건이 다르면 정책 분리 또는 스키마 확장이 필요하므로 기존 형식에 억지로 맞추지 않는다.
- 실제 Gemini 호출·정책 요약 품질·브라우저 통합 실행은 이 문서 작성 과정에서 검증하지 않았다.

참고: [프론트 챗봇](https://github.com/BoSo-dev/BoSo-frontend/blob/ba5c8a76d3a6cb73d581530da91e68526ef19d9e/src/chat.js), [프론트 정책](https://github.com/BoSo-dev/BoSo-frontend/blob/ba5c8a76d3a6cb73d581530da91e68526ef19d9e/src/policies.js), [서버 To-Do](https://github.com/BoSo-dev/BoSo-server/blob/56776dcddaab51ec58b63c56f929f4c34a68187a/app/modules/todos/service.py), [서버 오류](https://github.com/BoSo-dev/BoSo-server/blob/56776dcddaab51ec58b63c56f929f4c34a68187a/app/core/errors.py).
