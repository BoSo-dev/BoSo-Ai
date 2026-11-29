# 미검수 정책 분석 v1 — 백엔드 전달 안내

계약 기준: 서버 **969a305ccbb045afd311f966ddddec386fb1f807**.
구현 브랜치: `feat/collected-policy-analysis`. AI 기반 커밋은 `3f22a93`이며 이 구현은
검증 당시 미커밋 상태로 기록했다. 구현 커밋은 이 브랜치의 PR을 따른다.
패키지 이름/버전은 `boso-ai 0.1.0`을 유지한다. 실제 서버 적용 때는
검토·병합된 AI 구현의 **전체 Git SHA**로 의존성과 lock을 함께 갱신해야 한다.

- [입력 계약](https://github.com/BoSo-dev/BoSo-server/blob/969a305ccbb045afd311f966ddddec386fb1f807/docs/policy-change-detection.md)
- [출력·호출 계약](https://github.com/BoSo-dev/BoSo-server/blob/969a305ccbb045afd311f966ddddec386fb1f807/docs/policy-ai-analysis-v1.md)
- 공유 Schema는 `src/boso_ai/contracts/policy-ai-analysis-output-v1.schema.json`에
  원본 그대로 포함한다. wheel에도 포함하며 jsonschema + FormatChecker로 검증한다.
- 전체 입력·기대 출력 예시 7건은 `tests/fixtures/policy-ai-analysis-v1.examples.json`이다.
  실제 Gemini 출력은 `evidence/collected-policy-analysis/`에서 별도로 구분한다.

## 설치와 호출

Python 3.12 이상. 설치는 AI 저장소에서 `python -m pip install -e ".[dev]"`.
새 runtime 의존성 `jsonschema>=4.26,<5`는 공유 Schema를 별도 모델로 재정의하지 않고
실행 중 검증하기 위해 추가했다. FastAPI·DB·추가 AI SDK는 설치하지 않는다.

```python
from dataclasses import replace

from boso_ai.backend import analyze_collected_policy
from boso_ai.llm_client import GeminiClient, LLMSettings

client = GeminiClient(replace(LLMSettings.from_env(), max_attempts=1))
result = analyze_collected_policy(
    client=client,
    packet=change_packet,
    candidate_id=candidate_id,
    prompt_version="collected-policy-v1",
)
output = result.model_dump(mode="json")
```

`change_packet`은 계약 v1의 전체 envelope다. `candidate_id`로 정확히 한 new/changed
후보를 선택한다. baseline/unchanged는 거부한다. ID·출처·버전·counts·해시·원문·날짜를
사전 검증하며 선택한 before+after 원문은 계약 직렬화 기준 합계 256 KiB까지 허용한다.
잘라서 처리하지 않는다. 두 작업은 깊은 복사된 같은 원문으로 독립 실행한다.

환경변수는 기존 GEMINI_API_KEY/GEMINI_MODEL 및 선택적 GEMINI_TIMEOUT_SECONDS,
GEMINI_MAX_OUTPUT_TOKENS, LLM_TOTAL_TIMEOUT_SECONDS를 따른다. `.env`는 자동 로드하지
않는다. 서버는 자체 설정으로 LLMSettings를 구성해서 넘기며 AI `.env`로 대체하지 않는다.
전달한 client의 max_attempts가 1이 아니면 외부 호출 없이 AI_NOT_CONFIGURED다.
이 함수는 환경변수를 다시 읽거나 전달받은 client 설정을 수정하지 않는다.

기존 analyze_policy/summarize_policy/extract_policy_todos/챗봇의 공개 시그니처는 유지한다.
미검수 입력을 가짜 UUID·시행일·reuse_confirmed 값으로 확정 스냅샷에 끼워 넣지 않는다.

## 반환값과 오류

최상위 메타데이터는 wrapper가 검증된 입력과 client에서 복사한다. 모델은 각 작업의
`data`, `evidence`만 생성하고 출처는 고정 입력에서 연결한다. 최상위 needs_review는 항상 true다.

| status | 의미 |
| --- | --- |
| success | 두 작업의 구조·자동 근거 검증 통과. 승인·의미적 사실성 보증은 아님 |
| partial | 한 작업만 통과. 실패 작업의 data는 null, evidence는 [] |
| failed | 두 작업 실패 또는 사전 입력/공통 설정 실패 |

입력/크기/설정 오류는 최상위 error와 두 not_run 작업으로 반환한다.
제공자·형식·근거 오류는 해당 작업 error로 반환하고 다른 작업도 독립 실행한다.
retryable=true는 rate limit/timeout/unavailable에만 부여한다. 형식은 AI_RESPONSE_INVALID,
원본·인용·숫자·날짜·URL·범위 검증 실패는 AI_EVIDENCE_INVALID다. 고정 안전 문구만 반환한다.
전체 코드·문구는 기준 계약과 `collected_analysis.MESSAGES`가 일치한다.
KeyboardInterrupt/SystemExit 등 제어 예외는 성공이나 부분 성공으로 숨기지 않는다.

JSON Pointer는 RFC 6901 escape를 검증한다. 문자열 leaf의 직접 인용, 동일 작업의 target,
근거 ID·행동 키 유일성, 현재/이전 범위, 수치 토큰, 정확한 날짜 leaf, 원본 URL 전체 값,
나이·조건 코드·기간 순서·추가 확인 규칙을 검사한다. 인용의 의미까지 자동 판정하지는 않는다.
신청/확인 행동에 절차 표현이 없는 경우는 보수적으로 거부하므로 표현에 따른 거짓 음성도
가능하다. 공식성·재이용 권한과 기간/행동의 의미는 별도 사람 검수 대상이다.

## 검증과 증빙

```powershell
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
.venv\Scripts\python -m pytest
# 아래는 API 키를 읽지 않는 입력 검사·증빙 준비
.venv\Scripts\python scripts/evaluate_collected.py --output .local/ai-evaluation/collected-dry.json
# 환경변수에 키·모델을 별도로 준비한 경우에만 실제 호출
.venv\Scripts\python scripts/evaluate_collected.py --live --output .local/ai-evaluation/collected-live.json
```

평가 도구는 직접 작성한 **합성 계약 사례 3건**을 사용한다. 실정책 Gov24 수집·검수 완료로
보고하지 않는다. 기존 파일은 덮어쓰지 않는다. 각 사례 두 요청, 재시도 없이 실행하며
최종 응답과 합성 모델 원본 응답을 증빙에 기록한다. 운영 사용자·실제 비공개 원문에는
이 합성 평가 도구를 그대로 사용하지 않는다.

최종 실행 결과·자동화 로그·실패 이력·수동 품질 한계는
[증빙 안내](../evidence/collected-policy-analysis/README.md)를 따른다.

## 서버가 이어서 할 일

1. 검토한 AI SHA로 설치·잠금 파일을 갱신하고 실제 설치 패키지를 확인한다.
2. DB 후보에 저장된 고정 원래 변경 패킷으로 호출한다. 최신 unchanged 자료로 교체하지 않는다.
3. 공유 Schema와 독립 원문 검증 후 결과를 비공개 저장한다. partial을 성공 캐시로 쓰지 않는다.
4. 계약의 중복 키·동시 요청 잠금·재시도·실행 이력은 서버에서 관리한다.
5. 검수 승인·게시·버전 등록·개인화·To-Do·알림은 서버에서 수행한다.
   confirmation은 kind를 버려 공개 행동으로 변환하지 말고 비공개 후보로 유지한다.

이번 작업에서는 서버·프론트·운영 DB·수집 스케줄러·배포를 변경하지 않는다.
