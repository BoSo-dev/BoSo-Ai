# 정책 챗봇 — 4-B

기존 백엔드 모델 입력과 ModelReply 형식을 유지하면서, 정책 상담 프롬프트·검증·공통 Gemini 호출 연결을 AI 패키지에 준비했다. 수정 범위는 BoSo-Ai이며 프론트엔드와 백엔드의 실제 연결 교체는 6번 연동 작업이다. 별도 서버·정책 DB 검색·회원 인증·대화 저장·To-Do 생성을 추가하지 않는다.

## 호출

```python
from boso_ai.chatbot import answer_policy_question
from boso_ai.llm_client import GeminiClient, LLMSettings

reply = answer_policy_question(
    client=GeminiClient(LLMSettings.from_env()),
    payload=backend_model_payload,
)
# reply.answer, reply.references, reply.needs_more_info
# 기존 서버 ModelReply로 옮길 때 reply.model_dump(mode="json") 사용 가능
```

이 호출은 정책 후보가 있으면 실제 Gemini 요청을 보낸다. 설정은 기존 GEMINI_API_KEY·GEMINI_MODEL 등을 그대로 사용하며 새 키·패키지를 추가하지 않는다. `.env`는 자동 로드하지 않고, 질문·대화·판정 결과를 파일·로그·브라우저 저장소에 기록하지 않는다. 공통 클라이언트의 시간 초과·재시도·응답 크기 제한·JSON 검증을 재사용한다.

기존 CLI의 `--task`는 요약·To-Do만 지원한다. 이번 챗봇 진입점은 Python 함수이며 프론트에서 이 모듈이나 Gemini를 직접 호출하지 않는다.

## 입력과 관련 정책 선택

입력은 백엔드 `app/modules/chat/service.py`가 구성하는 **모델용 payload**다. 공개 TurnRequest나 원본 PolicySnapshot을 직접 전달하지 않는다.

| 필드 | 형식 |
| --- | --- |
| question | 비어 있지 않은 문자열, 최대 2000자 |
| conversation | 오래된 순서의 최근 질문·답변 쌍, 최대 3개. 질문 2000자·답변 4000자 이내 |
| policies | 서버가 선택한 후보, 최대 5개 |
| 각 정책 | version_id, title, summary, content, state, effective_from, effective_until, assessment, actions, source_keys |
| assessment | 서버가 계산한 state(eligible/not_eligible/unknown), reasons |
| actions | 최대 10개의 title, description, due_date. 기한 미확인은 null |

`ChatContext`는 추가 필드·중복 버전·잘못된 날짜·출처 키·잘못된 판정 상태를 거부한다. Python UUID·date와 JSON 문자열을 모두 받을 수 있다. 입력 내용을 잘라서 맞추지 않으며 직렬화된 전체 요청은 기존 128KiB 제한을 따른다. 잘못된 입력의 예외는 원문이나 값을 포함하지 않는 `ChatContextError`다.

역할 분담:

1. 백엔드가 명시된 policy_ids 또는 질문 검색·최근 대화 근거를 사용해 정책 후보를 찾고, 조회 권한·최신 버전·가상 자료 제외를 확인한다. 사용자 조건도 백엔드에서 판정한다.
2. AI는 전달받은 후보 안에서 질문·대화와 관련된 정책을 선택하고 `(version_id, source_key)` 참조를 반환한다. 별도 검색 알고리즘이나 DB 조회를 만들지 않는다. 질문이 모호하면 특정 정책을 단정하지 않고 정책명을 추가로 묻도록 지시한다.
3. 서버가 검증한 참조를 실제 출처 URL·제목과 현재 사용자 related_todos로 구성한다. AI 모듈은 URL·policy_id·사용자 To-Do를 생성하지 않는다.

사용자 ID·이메일·생년월일·비밀번호·토큰·임의 프로필 필드는 이 입력에 없다. 현재 assessment와 reasons로만 조건을 반영한다. 다만 사용자가 질문·과거 대화의 자유 텍스트에 적은 개인정보를 자동으로 탐지·익명화하는 기능은 아니므로, 호출 측에서 전달 범위를 검토해야 한다.

현재 서버는 content를 최대 2500자, 행동 설명을 500자로 제한해 전달한다. 이 단계는 전달된 범위를 그대로 사용하며 누락된 원문을 찾아 보완하지 않는다. 원문 전체 전달 여부·길이 조정은 서버 연동 시 함께 검토한다.

## 답변과 근거 검증

반환값은 기존 백엔드 ModelReply와 같은 세 필드다.

```json
{
  "answer": "가상 자료입니다. 적용 조건은 내 정보에서 확인해 주세요. 어떤 정책이 궁금한가요?",
  "references": [{
    "version_id": "00000000-0000-4000-8000-000000000003",
    "source_key": "sample_notice"
  }],
  "needs_more_info": true
}
```

- answer는 1~4000자이고 references는 최대 10개다. 추가 질문도 answer에 쓰며 clarifying_question·URL·related_todos 같은 필드를 추가하면 형식 오류다.
- 버전 UUID와 출처 키가 **같은 정책**의 허용 쌍인지 검사한다. 다른 정책의 출처·이력에만 있는 출처·모델이 만든 출처는 현재 근거가 아니다.
- 출처 없는 응답이나 미허용 참조가 하나라도 섞이면 기존 서버의 고정 안내·빈 참조·needs_more_info=true로 대체한다. 구조 자체가 잘못되었거나 제공자 호출이 실패한 경우는 고정 안내로 숨기지 않고 `LLMError`로 전파한다.
- 정책 후보가 없으면 모델을 호출하지 않고 정책명·필요한 조건을 묻는 고정 안내를 반환한다.
- 서버와 동일하게 전달된 후보 중 하나라도 assessment=unknown이면 모델이 false를 반환해도 needs_more_info=true로 유지한다. 입력의 판정이나 사유를 재계산하지 않는다. 비활성 정책의 판정은 서버의 not_eligible 값이어야 한다.
- eligible은 신청 승인·지급 보장이 아니며 not_eligible을 적격으로 바꾸지 않도록 지시한다. 적용 기간과 신청 마감일·완료 여부를 혼동하지 않고, 없는 조건·날짜·URL을 추정하지 않도록 지시한다.
- answer에서 내부 사유 코드를 그대로 표시하지 않고 나이·거주 지역·이용 교통카드 등 한국어로 설명하도록 지시한다. unknown은 확인할 정보를 짚어 구체적인 질문으로 마무리하고, not_eligible은 조건 미충족을 설명한다. 채팅 내용만으로 서버 판정을 변경하지 않는다. references의 실제 키는 번역하지 않는다.

근거 쌍의 일치만으로 문장의 의미적 정확성이 증명되지는 않는다. 본문 속 명령을 따르지 않도록 시스템 지침을 분리하지만, 실제 모델의 지시 우회 내성이나 잘못된 보장 표현까지 자동 검증하는 기능은 아니다. 실제 답변·금액·조건·날짜는 정책 담당과 교차 검수해야 한다.

## 프론트·백엔드 호환과 후속 연동

공개 API는 `POST /api/v1/chat/conversations/{id}/messages`의 request_id/question/policy_ids를 유지한다. 프론트 응답은 기존 TurnItem이며 sources·related_todos·external_used·대화 ID 등을 서버가 구성한다. AI의 ChatReply를 TurnItem 대신 직접 반환하지 않는다.

현 로컬 프론트 체크아웃에는 src/chat.js가 없다. 따라서 구현된 화면을 전제로 변경하지 않고 기존 AI_CONTRACTS와 실제 서버 스키마를 기준으로 내부 형식을 유지했다. 파일 모드 시연은 실제 모델 호출을 하지 않으며 API 키를 HTML·공개 설정에 넣지 않는다.

기존 백엔드 client.generate는 자동 교체되지 않는다. 6번의 [백엔드 연동](BACKEND_INTEGRATION.md)에 패키지 호출 어댑터·`LLM_*` → `CHAT_*` 매핑·서버 교체 검토 코드를 준비했다. 서버 작업 브랜치에서 적용한 뒤 한 경로만 사용한다. 이 AI 함수와 기존 서버 Gemini 호출을 연속 실행해 이중 과금·이중 응답을 만들지 않는다. request_id 중복 방지·사용자별 제한·DB 트랜잭션·대화/할 일 저장은 계속 서버 책임이다.

## 검증과 실제 호출 준비

`tests/fixtures/chat_context.example.json`은 직접 작성한 가상 자료이며 실서비스 근거가 아니다. 챗봇 payload에는 is_example 필드가 없으므로 AI 패키지가 공식 원문 여부를 자체 판정할 수 없다. 실서비스에서는 서버가 검수한 자료만 전달해야 한다.

테스트는 실제 Gemini를 호출하지 않고 정책·대화·판정의 요청 전달, 후보 안의 근거 선택, 혼합/없는 출처 대체, unknown 보존, 입력/응답 오류와 재시도 연결을 확인한다. 다음 명령은 전체 테스트이며 외부 모델 호출이 없다.

```powershell
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
.venv\Scripts\python -m pytest
```

실제 호출에는 로컬 환경변수 GEMINI_API_KEY와 JSON Schema 출력을 지원하는 GEMINI_MODEL이 필요하다. 키 값을 대화·명령 이력·PR에 붙이지 않는다. 검수한 공식 원문·출처 링크·버전 스냅샷도 준비해야 한다. 실제 계정·DB 비밀번호·Supabase 키는 이 모듈 검증에 필요하지 않다.

2026-11-29에 gemini-3.5-flash-lite를 실제 호출했다. 내부 사유 코드가 노출되는 응답을 확인해 지침을 보완한 후, 가상 자료의 나이·거주 지역 및 교통카드·교통수단 정보 부족 사례 2건을 재확인했다. 두 사례 모두 한국어 조건 명칭·구체적 확인 질문·needs_more_info=true·허용된 근거를 반환했다. 테스트 실행에만 최대 1회 요청·소켓 제한 30초·전체 예산 35초를 적용했으며 .env는 변경하지 않았다.

이는 소수 가상 사례의 확인이며 실제 공식 정책의 의미적 정확성·지시 우회 내성·서버/브라우저 통합은 미검증이다. 고정된 대역 답변을 실제 AI 품질 검증으로 간주하지 않는다. 기존 외부 계획서의 main 기준과 레포 AGENTS.md의 develop 기준은 여전히 다르며 이번 작업에서는 사용자가 지정한 feat/policy-chatbot을 유지했다.
