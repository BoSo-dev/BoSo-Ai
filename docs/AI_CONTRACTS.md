# BoSo AI 입출력 명세 초안

상태: **팀 검토 전 초안**. 정책 요약·To-Do 후보 추출·챗봇 구현에서 사용할 데이터 형식을 제안한다. HTTP 경로, 서버 프레임워크, LLM 제공자는 확정하지 않는다.

## 1. 책임과 호출 방식

| 구분 | 담당 범위 |
| --- | --- |
| 백엔드 → AI | 검수한 공식 정책 원문·버전, 필요한 사용자 조건, 질문 전달 |
| AI | 원문 기반 요약·행동 후보·조건·답변 생성, 근거와 정보 부족 상태 반환 |
| 백엔드 | 인증·정책 수집 및 저장·개인별 최종 적용 판단·To-Do 저장 및 완료 상태 관리 |
| 프론트엔드 | 요약·할 일·답변·공식 출처 표시 |

우선 세 기능을 독립된 Python 호출 단위로 설계한다. 별도 AI 서버가 필요한지는 백엔드 실행 환경 확인 후 결정하며, 아래 JSON은 전송 방식과 무관한 데이터 계약 예시다.

## 2. 공통 규칙

- 필드명은 영어 snake_case, 사용자에게 보여줄 문장은 한국어로 작성한다.
- 날짜는 `YYYY-MM-DD`, 시각은 시간대가 포함된 ISO 8601 문자열이다. 날짜가 없으면 `null`이며 임의로 추정하지 않는다.
- 정책 기준일 `as_of`는 호출자가 전달한다. 생년월일 원문 대신 해당 기준일의 나이를 전달한다.
- 출처는 입력 정책의 `policy_id`·`version`·`source_url`로 연결한다. 모델이 새 URL이나 정책 ID를 만들지 않는다.
- `null`은 확인되지 않음, `[]`는 확인된 항목 없음이다. 정보가 부족하면 `needs_review: true`와 사유를 반환한다.
- 이메일·이름·인증 토큰은 AI 입력에 포함하지 않는다. 사용자 조건은 관련 기능에서만 전달한다.
- 아래 정책·혜택·날짜는 계약 설명용 가상 데이터이며 실제 정책 안내에 사용하지 않는다.

### 정책 입력 `policy`

| 필드 | 형식 | 의미 |
| --- | --- | --- |
| `policy_id`, `version`, `title` | 문자열, 필수 | 백엔드가 부여한 정책 식별자·버전·제목 |
| `body`, `source_url` | 문자열, 필수 | 공식 원문과 출처 URL. 공식 출처 검수는 입력 준비 단계에서 수행 |
| `published_at`, `effective_at` | 날짜 또는 null, 필수 | 게시일·시행일 |
| `previous` | 객체 또는 null, 필수 | 비교용 이전 자료. 객체일 때 `version`, `body`, `source_url` 포함 |

### 사용자 조건 `user_context`

| 필드 | 형식 | 의미 |
| --- | --- | --- |
| `region` | 문자열 또는 null | 거주 지역. 지역 코드 체계는 백엔드와 합의 |
| `age` | 0 이상 정수 또는 null | `as_of` 기준 나이. 정책의 나이 산정 방식이 다르면 추가 확인 |
| `cards` | 문자열 배열 또는 null | 보유 카드. null은 미입력, 빈 배열은 보유 카드 없음 |
| `transport_modes` | 문자열 배열 또는 null | 주요 이동 수단. 허용 값은 백엔드와 합의 |

## 3. 정책 요약

입력: `as_of`, `policy`. 출력: 다음 예시의 `data`.

요약·To-Do 추출 공통 요청 예시:

```json
{
  "request_id": "example-summary-1",
  "as_of": "2026-11-28",
  "policy": {
    "policy_id": "sample-policy-1",
    "version": "v2",
    "title": "샘플 카드 재등록 안내",
    "body": "샘플 카드 이용자는 2027년 1월 31일까지 재등록해야 합니다. 절차는 공식 안내 페이지에서 확인하세요.",
    "source_url": "https://example.org/sample-policy",
    "published_at": "2026-11-28",
    "effective_at": null,
    "previous": null
  }
}
```

응답 예시:

```json
{
  "request_id": "example-summary-1",
  "data": {
    "policy_id": "sample-policy-1",
    "policy_version": "v2",
    "summary": "샘플 정책 이용자는 안내 기간에 재등록해야 합니다.",
    "changes": [],
    "eligibility_text": "샘플 카드 이용자",
    "effective_at": null,
    "deadline": "2027-01-31",
    "sources": [{"policy_id": "sample-policy-1", "version": "v2", "source_url": "https://example.org/sample-policy"}],
    "needs_review": true,
    "review_reasons": ["이전 원문이 없어 변경 전후를 비교할 수 없습니다."]
  },
  "error": null
}
```

`changes`는 `before`, `after`, `evidence` 문자열을 가진 객체 배열이다. 이전 자료가 없으면 비교 결과를 생성하지 않는다. 원문에 서로 다른 신청 기한이 여러 개 있으면 단일 `deadline`은 null로 두고 상세 요약과 검토 사유에 구분한다.

## 4. To-Do 후보 추출

입력: `as_of`, `policy`. 사용자별 최종 판단 전의 정책 단위 후보를 반환한다.

```json
{
  "request_id": "example-todo-1",
  "data": {
    "policy_id": "sample-policy-1",
    "policy_version": "v2",
    "actions": [{
      "action_code": "reregister",
      "title": "샘플 카드 재등록하기",
      "deadline": "2027-01-31",
      "steps": ["공식 안내 페이지에서 재등록 절차를 확인하세요."],
      "conditions": [{"field": "cards", "operator": "contains", "value": "sample_card"}],
      "official_url": "https://example.org/sample-policy",
      "evidence": "샘플 카드 이용자는 2027년 1월 31일까지 재등록해야 합니다.",
      "needs_review": false,
      "review_reasons": []
    }],
    "needs_review": false,
    "review_reasons": []
  },
  "error": null
}
```

- 초기 조건은 `region/eq/문자열`, `age/gte/정수`, `age/lte/정수`, `cards/contains/문자열`, `transport_modes/contains/문자열` 조합만 지원하는 안이다. 배열의 조건은 모두 충족(AND)해야 한다.
- OR·예외 조건 등 표현할 수 없는 조건은 누락해 확정하지 않고 `needs_review: true`와 원문 근거를 반환한다. 조건 배열이 비어 있다고 전체 사용자 대상이라고 판단하지 않는다.
- 행동이 없다는 것이 확인되면 `actions: []`. 자료가 불완전하면 빈 배열과 함께 검토 필요 상태를 반환한다.
- `action_code`는 동일 정책 내 행동 종류를 식별하는 제안 값이다. 백엔드가 검증·정규화하고 정책 ID·버전과 함께 중복을 관리한다. 모델 출력만으로 영구 식별자나 저장 키를 확정하지 않는다.
- 완료 상태·사용자별 To-Do ID는 AI가 생성하지 않는다. 정책 버전 갱신 시 기존 완료 상태 유지 여부는 백엔드가 결정한다.

## 5. 챗봇

입력: `as_of`, `message`(문자열), `history`(role이 user 또는 assistant인 메시지 배열), `user_context`, `policies`(정책 배열). 최초 질문은 `history: []`로 전달한다. 백엔드가 허용한 정책만 전달하며 사용자 대화 이력은 정책 근거로 취급하지 않는다.

챗봇 요청에서도 `request_id`는 필수다. `history`의 각 항목은 `role`, `content` 문자열을 가진다. `user_context`의 네 필드는 모두 전달하며 모르는 값은 null로 둔다. `policies`의 항목은 위 `policy`와 같은 구조다.

```json
{
  "request_id": "example-chat-1",
  "data": {
    "answer": "어떤 교통카드를 이용 중인지 알려주시면 제공된 정책을 기준으로 안내할게요.",
    "sources": [],
    "related_policy_ids": [],
    "clarifying_question": "현재 이용 중인 교통카드는 무엇인가요?",
    "needs_review": false,
    "review_reasons": []
  },
  "error": null
}
```

사실을 안내하는 답변은 정책 요약과 같은 형식의 `sources`를 포함한다. 근거가 없으면 확인 불가를 알리고, 사용자 조건이 부족하면 추가 질문을 한다. 적용 여부를 확정하거나 신청·저장·완료 처리를 수행하지 않는다. 관련 정책 링크는 `related_policy_ids`를 백엔드가 실제 화면 링크로 변환한다.

## 6. 오류 계약

모든 응답은 `request_id`(호출자가 부여한 추적 ID), `data`, `error`를 가진다. 성공은 `error: null`, 실패는 `data: null`로 반환한다.

```json
{
  "request_id": "example-error-1",
  "data": null,
  "error": {"code": "INVALID_INPUT", "message": "정책 원문이 필요합니다.", "retryable": false}
}
```

| 코드 | 상황 | 재시도 |
| --- | --- | --- |
| `INVALID_INPUT` | 필수 필드 누락·형식 오류 | false |
| `MODEL_TIMEOUT` | 모델 응답 시간 초과 | true |
| `MODEL_UNAVAILABLE` | 일시적 제공자 장애·호출 제한 | true |
| `INVALID_MODEL_OUTPUT` | 출력 형식·근거 검증 실패 | false |
| `CONFIGURATION_ERROR` | 키·모델 설정 누락 또는 잘못된 설정 | false |

근거 부족·질문 범위 밖·추가 질문은 정상 응답으로 처리한다. 오류 응답에 API 키·원문 대화·제공자 내부 예외를 노출하지 않는다. 재시도 횟수와 시간 제한은 공통 모델 호출 구현에서 합의한다.

## 7. 팀 합의가 필요한 항목

- 팀원: 사용자 조건의 코드·허용 값, 챗봇 입력·출력 검토.
- 공동: To-Do 조건 표현과 행동 코드, 복수 기한 처리, 백엔드 호출 방식 확정.
- 백엔드와 확인: 정책 버전 관리, 개인별 적용 판단, 저장·중복·완료 상태 정책.
- 모델 제공자·서버 프레임워크·호출 제한·대화 길이 제한은 미정이다.

이 문서는 합의 전 초안이다. 상대 검토 후 확정된 계약을 기준으로 기능을 구현한다.
