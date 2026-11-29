# BoSo AI

**교통 정책을 이해하고, 나에게 필요한 행동으로 연결하는 BoSo의 AI 패키지입니다.**

BoSo는 K-패스·기후동행카드 등 교통 정책의 핵심 내용과 변경사항을 살펴보고,
개인별 할 일을 관리하며, 정책에 관해 질문할 수 있는 서비스입니다.
이 저장소는 서비스에 필요한 **정책 요약, To-Do 후보 추출, 정책 기반 챗봇**을 구현합니다.

## 주요 기능

| 기능 | AI가 하는 일 | 활용 방식 |
| --- | --- | --- |
| 정책 요약 | 대상·혜택·절차를 요약하고 이전 원문이 있으면 변경사항을 비교 | 검수 후 정책 안내에 활용 |
| To-Do 후보 추출 | 조건·필요 행동·명시된 기한·출처와 인용을 구조화 | 백엔드가 검수된 정책과 사용자 정보를 바탕으로 개인별 할 일 구성 |
| 정책 기반 챗봇 | 백엔드가 전달한 정책·판정·최근 대화를 근거로 질문에 답변 | 답변과 정책 근거를 반환하고, 근거가 부족하면 추가 확인 안내 |
| 수집 원본 분석 | 수집된 신규·변경 후보에서 요약과 조건·행동 후보를 독립적으로 분석 | 검수 전 비공개 후보로 전달하며 작업별 성공·실패 구분 |

AI가 생성하는 요약과 행동은 **검수 후보**입니다. 정책 적용 여부를 확정하거나
사용자의 할 일을 직접 등록·완료 처리하지 않습니다.

## 서비스에서 AI가 동작하는 방식

AI는 백엔드에 설치하는 Python 패키지입니다. 프론트엔드는 백엔드 API를 사용하고,
백엔드는 필요한 시점에 AI 함수를 호출합니다. 별도의 AI 웹서버는 사용하지 않습니다.

```mermaid
flowchart LR
    User[사용자] <--> Front[프론트엔드]
    Front <--> Back[백엔드 API]
    Back <--> DB[(DB)]
    Back --> AI[BoSo AI 패키지]
    AI <--> Gemini[Gemini API]
    AI --> Back
```

### 정책 요약·할 일 후보는 검수 후 반영합니다

정책 원문 → 입력 검증 → Gemini 분석 → 응답 형식·근거 검증 → 팀원 검수 → 백엔드 반영

- **정책 스냅샷 분석**: 버전·시행일·출처가 정리된 원문에서 요약과 To-Do 후보를 생성합니다.
- **수집 원본 분석**: 변경 패킷에서 선택한 신규·변경 후보를 분석합니다. 요약·추출 중
  한 작업만 통과하면 `partial`, 모두 실패하면 `failed`로 반환하며 항상 검수가 필요합니다.
- 정책 화면을 조회하거나 사용자의 할 일을 조회할 때마다 AI 분석을 실행하지 않습니다.
  검수·등록과 사용자별 적용은 백엔드의 별도 처리입니다.

### 챗봇은 질문을 받을 때 답변을 생성합니다

사용자 질문 → 백엔드의 인증·정책 선택·판정 → AI의 답변 생성·근거 검증 → 백엔드 → 화면

AI는 전달받은 정책 범위에서 답하고 참조 정보를 반환합니다.
DB 검색·대화 저장·출처 링크 구성·사용자별 할 일 연결은 백엔드가 담당합니다.

| 구성 요소 | 담당 범위 | 저장소 |
| --- | --- | --- |
| 프론트엔드 | 화면, 사용자 입력, API 요청, 결과 표시 | [BoSo-frontend](https://github.com/BoSo-dev/BoSo-frontend) |
| 백엔드 | 인증, 정책 데이터 관리, DB 저장, 개인화 판정, 할 일·대화·알림 처리 | [BoSo-server](https://github.com/BoSo-dev/BoSo-server) |
| AI | 입력 준비, Gemini 호출, 요약·추출·답변 생성, 응답 검증 | 현재 저장소 |

## AI 결과를 검증하는 방법

모델이 JSON을 반환했다는 이유만으로 성공 처리하지 않습니다.

1. **입력 확인**: 원문·버전·출처·기준일 등 호출 계약을 검증합니다.
2. **작업별 생성**: 요약·추출·챗봇 지침과 구조화된 출력 스키마를 사용합니다.
3. **응답 확인**: Pydantic 또는 공유 JSON Schema로 필드·타입·허용값을 검증합니다.
4. **근거 대조**: 작업 계약에 따라 출처, 직접 인용, 행동별 기한·URL 등을 입력과 대조합니다.
5. **검수 전달**: 정책 후보와 확인이 필요한 사유를 반환하고, 최종 반영은 백엔드에서 처리합니다.

정책 원문과 사용자 질문은 분석할 데이터로 취급합니다. 원문 안의 지시로 시스템 지침을
바꾸거나 도구를 실행하지 않습니다. 잘린 응답이나 검증 실패를 정상 결과로 숨기지 않습니다.

자동 검증은 **내용의 의미적 정확성을 보증하지 않습니다.** 실제 정책 추출의 반복 안정성,
상충 정보 해석, 원문 속 지시문에 대한 내성은 개선·교차 검수가 필요합니다.
현재 평가에서는 실제 원본 6건의 요약·추출 전체 성공이 0건으로, 운영 품질 목표에
도달하지 못했습니다. 상세 결과는 [실제 정책 품질 평가](evidence/collected-policy-quality/REPORT.md)를 참고하세요.

## 설치와 실행

Python **3.12 이상**이 필요합니다. 저장소 루트에서 실행합니다. 아래는 PowerShell 기준입니다.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m boso_ai
```

macOS/Linux에서는 `.venv\Scripts\python`을 `.venv/bin/python`으로 바꿉니다.
마지막 명령은 CLI 사용법을 출력합니다. 웹 화면은 프론트엔드에서 실행합니다.

### API 키 없이 입력 확인

```powershell
.venv\Scripts\python -m boso_ai --input tests/fixtures/policy_context.example.json --allow-examples
```

가상 정책 입력을 검증하며 Gemini를 호출하지 않습니다.

### 실제 Gemini 호출

실행 환경에 `GEMINI_API_KEY`와 `GEMINI_MODEL`을 준비한 뒤 `--live`를 명시합니다.
키와 모델명에는 기본값이 없으며, AI 패키지는 `.env`를 자동으로 읽지 않습니다.
설정 항목은 [.env.example](.env.example)과 [모델 호출 안내](docs/LLM_CLIENT.md)를 참고하세요.

```powershell
# 가상 정책 요약
.venv\Scripts\python -m boso_ai --input tests/fixtures/policy_context.example.json --task summary --allow-examples --live

# 가상 정책의 To-Do 후보 추출
.venv\Scripts\python -m boso_ai --input tests/fixtures/policy_context.example.json --task todos --allow-examples --live
```

결과는 검수용 JSON으로 출력됩니다. 위 예시는 실제 정책이 아닌 가상 자료이며,
실제 호출에는 모델 사용량이 발생합니다. API 키는 프론트엔드나 Git에 넣지 않습니다.

## 백엔드에서 사용하는 함수

| 진입점 | 용도 |
| --- | --- |
| `boso_ai.summary.summarize_policy` | 정책 스냅샷의 요약 후보 생성 |
| `boso_ai.todos.extract_policy_todos` | 정책 스냅샷의 조건·행동 후보 추출 |
| `boso_ai.backend.analyze_policy` | 동일 스냅샷의 요약·To-Do 후보를 함께 생성 |
| `boso_ai.backend.analyze_collected_policy` | 수집된 변경 패킷의 후보 분석 |
| `boso_ai.chatbot.answer_policy_question` | 정책 기반 질문 답변 |
| `boso_ai.backend.generate_chat_reply` | 기존 백엔드 챗봇 설정·오류 계약에 맞춘 호출 |

백엔드는 AI 패키지 의존성을 **Git 커밋 SHA로 고정**합니다. 이 저장소에 변경을 병합해도
실행 중인 서버에 자동 반영되지 않습니다. 백엔드의 의존성과 잠금 파일을 함께 갱신하고
연동 검증·배포를 진행해야 합니다.

호출 예시와 입력·출력 계약은 [백엔드 연동 안내](docs/BACKEND_INTEGRATION.md),
[수집 원본 분석 안내](docs/COLLECTED_POLICY_ANALYSIS.md)를 참고하세요.

## 프로젝트 구조

```text
src/boso_ai/
├── policy_context.py       # 정책 스냅샷 입력 검증·준비
├── summary.py / todos.py   # 요약·To-Do 추출 진입점
├── chat_context.py         # 챗봇 입력·근거 구성
├── chatbot.py             # 정책 질문 답변 진입점
├── collected_context.py    # 수집 원본·변경 패킷 입력 검증
├── collected_analysis.py   # 수집 후보의 작업별 분석
├── collected_validation.py # 수집 분석 결과의 형식·근거 검증
├── contracts/             # 백엔드와 공유하는 JSON Schema
├── llm_client.py           # 공통 Gemini 호출·시간 제한·오류 처리
├── prompts.py              # 작업별 모델 지침
├── results.py              # 스냅샷 분석·챗봇 결과 계약
└── backend.py              # 백엔드 연동 함수
tests/                     # 회귀 테스트·가상 입력 자료
scripts/                   # 평가 실행 도구
evidence/                  # 평가 결과·품질 검수 기록
docs/                      # 기능 계약·연동·운영 문서
```

## 테스트와 평가

```powershell
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
.venv\Scripts\python -m pytest
```

기본 테스트는 실제 Gemini를 호출하지 않습니다. 실제 서버 계약 검증은 서버 환경을
별도로 준비해야 하며, 실제 모델 평가·운영 DB·브라우저 통합 검증과 구분합니다.
GitHub CI는 Python 3.12·3.14에서 코드 검사와 테스트를 실행하고,
wheel 빌드·설치 후 저장소 밖에서 패키지 import와 CLI 실행을 확인합니다.

## 상세 문서

| 주제 | 문서 |
| --- | --- |
| 정책 입력·요약·To-Do | [입력 준비](docs/POLICY_CONTEXT.md) · [정책 요약](docs/POLICY_SUMMARY.md) · [To-Do 추출](docs/POLICY_TODOS.md) |
| 챗봇·모델 호출 | [정책 챗봇](docs/POLICY_CHATBOT.md) · [Gemini 설정·오류](docs/LLM_CLIENT.md) |
| 서버 연동 | [연동 어댑터](docs/BACKEND_INTEGRATION.md) · [수집 원본 분석 v1](docs/COLLECTED_POLICY_ANALYSIS.md) |
| 평가·운영 | [회귀 평가](docs/AI_EVALUATION.md) · [실제 정책 평가 증빙](evidence/collected-policy-quality/REPORT.md) · [배포·갱신·장애 대응](docs/AI_RELEASE.md) |
| 개발 규칙 | [AGENTS.md](AGENTS.md) · [커밋 스킬](.agents/skills/commit/SKILL.md) · [PR 스킬](.agents/skills/pr/SKILL.md) |
