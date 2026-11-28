# 백엔드 연동 — 6번

아래의 미적용 설명은 6번 작업 당시 기록이다. 8번 준비 시점에는 형제 서버의
`f8bb5f6e6f211b0fae445eb2ad954fc879d7bee2`에서 실제 AI 호출부 적용을 확인했고,
해당 서버 소스로 계약 테스트 2개가 통과했다. 현재 배포 절차와 한계는
[배포 준비 안내](AI_RELEASE.md)를 따른다.

사용자 지정 범위에 따라 **BoSo-Ai만 수정했다.** 서버 적용 코드는 `integration/server_chat_client.py`에 검토용으로 준비했으며, BoSo-server의 develop·설정·의존성·운영 DB에는 적용하지 않았다. 별도 웹서버나 새 공개 API를 만들지 않고 Python 패키지를 같은 서버 프로세스에서 호출하는 방식을 준비했다.

실제 계약 검증에 사용한 로컬 BoSo-server 커밋은 `56776dcddaab51ec58b63c56f929f4c34a68187a`다. 서버가 변경되면 아래 선택 검증을 다시 실행해 호환성을 확인한다.

## 정책 요약·To-Do 연결

```python
from boso_ai.backend import analyze_policy
from boso_ai.llm_client import GeminiClient, LLMSettings

analysis = analyze_policy(
    client=GeminiClient(LLMSettings.from_env()),
    reference_date=reference_date,
    policy=current_snapshot.model_dump(),
    previous=previous_snapshot.model_dump() if previous_snapshot else None,
)
review_packet = analysis.model_dump(mode="json")
```

`current_snapshot`은 실제 서버의 내부 PolicySnapshot이다. 날짜·UUID Python 값도 지원한다. 예시 자료는 allow_examples=True를 별도로 명시해야 한다. 입력을 먼저 검증하고 동일한 원문 스냅샷으로 기존 summarize_policy와 extract_policy_todos를 호출한다. 원래 입력 사전이 호출 중 변경되어도 두 기능에 서로 다른 버전을 전달하지 않는다. 한 작업이 실패하면 일부 성공을 완성된 분석 결과로 반환하지 않는다. 이미 실행된 외부 호출의 사용량까지 취소하는 트랜잭션은 아니다.

반환 `PolicyAnalysis`:

- context: 기준일, 현재·이전 정책 ID/버전/원문/시행일/출처 키·URL·확인일·이용 확인 정보
- summary: 기존 SummaryCandidate
- todos: 기존 TodoCandidate, 행동별 기한·URL·인용 포함

이 결과는 **검수 자료이며 PolicyVersionInput이나 DB 등록 파일이 아니다.** needs_review=false도 검수 완료를 뜻하지 않는다. 서버의 기존 summary/change_summary/eligibility/actions 필드와 관련되지만 후보 전체를 그대로 등록하지 않는다.

실제 등록 전에는 담당자가 요약·조건·행동·인용·출처를 검수하고, 기존 action_key와 대응을 확정해야 한다. 검수일·검수 담당·category·lifecycle 등 서버 필드를 사람이 확정한 뒤 허용된 값만 PolicyVersionInput으로 옮긴다. change_summary=null일 때 임의의 최초 등록 설명으로 자동 치환하지 않는다. 기존 버전은 수정하지 않고 검수된 새 버전으로 등록한다. 동일 action_key의 사용자별 중복·완료 상태·개인화 재계산은 기존 서버 서비스가 처리한다.

analysis는 동기 모델 호출 두 건을 포함한다. 정책 목록 GET이나 사용자 To-Do GET에서 자동 실행하지 말고 검수·관리 작업의 명시적 경로에서 실행한다. 서버의 사용자별 To-Do 동기화에 AI 추출을 섞지 않는다. 요약/추출 입력·모델 실패는 기존 PolicyContextError/LLMError로 전달하며 새 정책 AI HTTP API·상태 코드를 임의로 추가하지 않는다.

## 챗봇 교체 경계

기존 서버 `app/modules/chat/service.py`의 client.generate(settings, payload) 호출 지점을 유지한다. 검토용 `integration/server_chat_client.py`는 기존 서버 client.py **전체를 교체할 내용**이다. 기존 HTTP 구현에 추가로 호출하는 코드가 아니다.

```python
from boso_ai.backend import generate_chat_reply
from app.core.errors import AppError
from app.modules.chat.schemas import ModelReply

def generate(settings, payload):
    reply = generate_chat_reply(settings, payload, error_factory=AppError)
    return ModelReply.model_validate(reply.model_dump(mode="json"))
```

서버에 적용하기 전에 별도 서버 작업 브랜치와 리뷰가 필요하다. 그 브랜치에서 다음을 함께 처리한다.

1. 검증한 AI 통합 커밋을 패키지 의존성으로 고정한다. 개발 중에는 형제 패키지 설치도 가능하지만 운영 pyproject.toml·uv.lock은 특정 Git 커밋 또는 고정 배포 버전을 사용한다. floating develop과 상대 editable 경로를 운영 배포 기준으로 사용하지 않는다.
2. 기존 client.py를 검토용 코드로 교체하고 기존 Gemini HTTP 호출을 제거한다. AI 함수와 구 클라이언트를 연속 실행하지 않는다.
3. `uv sync --locked --extra dev`, 서버의 관련 테스트와 `uv run python scripts/check.py`를 수행한다. Docker 빌드에서도 AI 패키지가 설치되는지 별도 확인한다. 이번 작업에서 이 설치·교체·배포 명령을 서버에 실행하지 않았다.

AI 패키지는 FastAPI·서버 app 모듈을 import하지 않는다. 기본 BackendChatError는 서버 HTTP 처리기에 자동 등록되지 않으므로, 실제 서버 연결에는 반드시 error_factory=AppError를 사용한다. ModelReply → TurnItem 변환, Citation의 URL·제목 구성, 사용자별 related_todos, 권한·요청 중복·DB 트랜잭션은 계속 서버가 담당한다. 공개 프론트 입력/출력 형식은 변경하지 않는다.

## 설정과 시간 제한

`chat_settings()`는 전달받은 기존 ChatSettings의 gemini_api_key(SecretStr 또는 문자열), gemini_model, gemini_timeout_seconds, gemini_max_output_tokens만 사용한다. AI 프로세스 환경변수나 AI 레포 .env의 값을 서버 설정에 덮어씌우지 않는다. 비밀 키는 repr·오류·로그로 출력하지 않는다.

서버는 DB 잠금을 유지한 상태에서 동기 호출하므로 **기존과 같이 최초 1회만 요청**하고 서버 타임아웃을 전체 재시도 예산에도 적용한다. AI의 기본 3회 재시도를 자동 적용해 DB 잠금 시간을 늘리지 않는다. urllib의 소켓 제한이 엄격한 강제 취소 wall-clock 마감은 아니라는 기존 제한은 유지한다. 정책 분석은 전달한 GeminiClient 설정을 사용한다.

서버의 유효한 최소 출력 토큰 128을 지원하도록 LLMSettings 범위를 128~8192로 조정했다. 기존 서버 ChatSettings의 범위는 128~2048이며 변경하지 않았다. 너무 낮은 설정으로 출력이 잘리면 기존 LLM_INVALID_RESPONSE 오류가 발생한다.

## 공통 오류 변환

공개 챗봇 오류는 기존 AppError 형태와 코드를 유지하고 외부 응답·질문·대화·키를 포함하지 않는다.

| AI 내부 오류 | 기존 서버 오류 | HTTP |
| --- | --- | --- |
| LLM_NOT_CONFIGURED | CHAT_NOT_CONFIGURED | 503 |
| LLM_RATE_LIMITED | CHAT_PROVIDER_RATE_LIMITED | 503 |
| LLM_INVALID_RESPONSE / LLM_BLOCKED | CHAT_PROVIDER_INVALID_RESPONSE | 502 |
| LLM_TIMEOUT / LLM_UNAVAILABLE / LLM_AUTH_ERROR / LLM_REQUEST_REJECTED | CHAT_PROVIDER_UNAVAILABLE | 503 |
| 서버가 구성한 잘못된 모델 payload / LLM_INVALID_INPUT | CHAT_PROVIDER_UNAVAILABLE | 503 |

잘못된 내부 payload를 프론트 사용자 입력 오류로 노출하지 않는다. 공개 question/policy_ids 검증 실패의 기존 422 VALIDATION_ERROR는 서버 라우터가 그대로 처리한다. 정책 후보의 미허용 근거·빈 근거는 4-B의 고정 안내 정책을 유지한다.

## 재현 검증

기본 AI 검사에는 형제 저장소·FastAPI·SQLAlchemy가 필요 없다.

```powershell
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
.venv\Scripts\python -m pytest
```

실제 서버 계약 검증은 `BOSO_SERVER_ROOT`가 없으면 명시적으로 skip된다. 실행하려면 서버 의존성이 설치된 Python을 사용하고 현재 디렉터리는 **BoSo-Ai**로 유지한다. 다음은 PowerShell 예시이며 테스트 프로세스에만 적용한다.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$env:BOSO_SERVER_ROOT = (Resolve-Path ../BoSo-server).Path
$env:PYTHONDONTWRITEBYTECODE = '1'
../BoSo-server/.venv/Scripts/python -m pytest tests/test_server_contracts.py -q --basetemp=.venv/pytest-server-contracts
```

형제 서버는 테스트가 읽기만 하며 pyc도 작성하지 않는다. 7번부터는 검토용 wrapper로 교체하지 않고 서버에 적용된 실제 client.generate를 사용한다. 따라서 서버 PR #11 적용 이후의 코드를 지정해야 한다. 모델 HTTP는 대역이며 새 Gemini 호출을 하지 않고, 테스트 DB는 AI 작업 폴더 아래 임시 SQLite만 사용한다. HTTP 검증은 인증된 사용자 의존성을 주입하므로 JWT 발급/인증 자체의 통합 테스트는 아니다. 최신 검증 커밋과 결과는 [평가 기록](AI_EVALUATION.md)을 따른다.

확인 범위:

- 실제 PolicySnapshot → 동일 버전의 요약/추출 → 출처·기한 보존
- 명시적인 검수 후 허용 필드로 새 버전을 등록하고 기존 To-Do ID·중복 방지를 유지
- 실제 챗봇 HTTP 응답·출처·본인 관련 할 일·대화 이력 전달
- 같은 request_id 재호출 시 추가 모델 호출 없음
- 제공자 실패 시 기존 HTTP 오류 형식 유지 및 대화 저장 롤백

운영 서버 적용·PostgreSQL/Supabase·Docker 설치·브라우저 연결·새 실제 Gemini 호출은 이번 검증에 포함하지 않는다. 기존 4-B의 실제 모델 소규모 확인과 이번 대역 연동 검증을 구분한다.
