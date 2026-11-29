# 미검수 정책 분석 품질 개선 결과

2026-11-29. 구현·자동화 검증은 완료했으나 **실제 정책의 추출 안정성과 success 90% 목표는 미달**이다.
이 결과를 운영 품질 승인으로 사용하면 안 된다. 커밋·Push·PR 변경·배포는 하지 않았다.

## 기준과 계약

- AI 기준: `49c6e08379e23c41e8e1da56ac8f1c1408c51620`, `feat/collected-policy-analysis`.
- [기존 PR #13](https://github.com/BoSo-dev/BoSo-Ai/pull/13)은 재확인 시 open·미병합이며 head가 위 SHA다.
  조회 결과는 `pr-state.json`이다. 이번 수정은 해당 브랜치의 미커밋 변경이다.
- 백엔드 계약 기준 `969a305ccbb045afd311f966ddddec386fb1f807` 유지.
  이후 서버 PR #15에서 공유한 실제 원본을 읽었으며 서버·프론트·운영 DB는 수정/접속하지 않았다.
- `compatibility.json`: 공유 Schema 바이트, 공개 함수 인자, 수신 Schema 제약,
  validate_evidence/pointer/leaves/safe_url의 AST가 기준과 같음을 확인했다.
  기존 `evidence/collected-policy-analysis/` 파일도 바이트 그대로다.
- status·오류 코드·retryable·application/confirmation·기존 챗봇 인터페이스 유지.
  max_attempts=1이며 내부 자동 재시도나 잘못된 응답 보정은 없다.

## 실제 실패 원인

`historical-failures.json`은 이전 실제 실행 38개 작업의 재검사다.
원본 응답이 있는 32개는 작업 Schema를 통과했지만 9개가 근거 검사에 실패했다.
원본이 없는 6개는 성공/실패의 자세한 응답 원인을 추정하지 않았다.

- coverage 누락 5개: /benefits, /application_method, /eligibility 및 기간 날짜의 target 누락.
- /data/summary 접두사 Pointer 오류 1개, evidence 중복 1개.
- action.evidence_ids가 해당 행동 target이 없는 ID를 참조한 오류 1개.
- 변경 description에 before/after 양쪽 근거를 연결하지 못한 오류 1개.
- 첫 10초 대조에서는 timeout도 발생했다. timeout과 프롬프트 효과를 혼동하지 않도록
  같은 30초 조건의 전후 비교를 추가했다. .env나 전달받은 client의 기본값은 변경하지 않았다.
- 실제 Gov24에서는 literal 역슬래시+r/n의 개행 변환, 문자열 인용 없는 숫자 조건,
  조건 코드 인용의 범위 불일치, 추가 조건의 confirmation 플래그 오류가 확인됐다.
- 최종 실제 추출 2건은 HTTP200이어도 finishReason=MAX_TOKENS였다(각 4079 출력 토큰,
  설정 한도4096). 초기 합성 응답만으로 토큰 부족이라고 추정하지 않고 실제 메타데이터로 확인했다.
- 8192 별도 진단 1건은 STOP으로 끝났으나 confirmation 플래그 검사에서 실패했다.
  토큰을 늘리면 모두 해결된다는 근거는 없다. 429·503도 발생했고 모두 보존했다.

## 변경한 구현

| 파일 | 변경 |
| --- | --- |
| src/boso_ai/prompts.py | 수집 원본용 공통/요약/추출 지침, 필드→target 표, 유효한 독립 합성 few-shot, Pointer escape·직접 인용·기간·행동 ID 역검사 |
| src/boso_ai/collected_analysis.py | 공통 프롬프트 재사용, 실제 문자열 leaf의 source_paths 목록을 모델 입력에 추가. 공개 packet과 raw는 그대로 |
| src/boso_ai/collected_validation.py | 모델용 Schema description만 보강. 공유 Schema와 수신 제약/근거 검사 불변 |
| src/boso_ai/llm_client.py | 미검수 생성 문법에 실제 field_path enum, 존재 가능한 target enum, minItems=1, raw의 안전 URL/null 선택지를 제공. 기존 generate 경로 불변 |
| scripts/evaluate_policy_quality.py | 독립 실제 요청 기록·토큰·시간·원본 응답·모든 실패를 보존하는 평가 도구 |
| tests/test_policy_quality.py | 14개 회귀: 과거 잘못된 응답 거부, 예시 유효성, 원문 보존, 생성 문법, literal 개행 구분, 평가 계측 |
| README.md | 이 보고서 링크 |

제공자 생성 제약과 수신 계약을 분리했다. enum/minItems 등 제공자 지원 범위는
[공식 구조화 출력 문서](https://aistudio.google.com/docs/structured-output)를 참고했다.
모델이 만든 필드·ID·인용문을 사후 수정해 통과시키지 않는다.
`*.before.txt`, `*.after.txt`, `changes.patch`가 수정 전후 코드이며
`*.prompt-only.txt`는 중간 프롬프트 단계다. 최종 코드 SHA는 compatibility.json에 기록했다.

## 고정 자료와 비교

합성12건 + 실제 Gov24 원문6건, 총18건의 같은 입력·같은 기대값·같은 모델로 비교했다.
모델 gemini-3.5-flash-lite, timeout30초, total35초, 최대4096토큰, max_attempts1.
전후 각36 HTTP 요청이며, 실제 원문 비교 양쪽 모두 사례 간15초 휴지를 적용했다.
합성 최종에는 8초 휴지가 있어 제공자 부하 시점·호출 속도까지 통제한 인과 실험은 아니다.
숫자는 반올림했으며 분모와 원본은 `comparison.json`에 있다.

| 지표 | 이전 | 최종 |
| --- | ---: | ---: |
| success | 2/18 (11.1%) | 9/18 (50.0%) |
| partial | 11/18 (61.1%) | 8/18 (44.4%) |
| failed | 5/18 (27.8%) | 1/18 (5.6%) |
| summary 성공 | 13/18 (72.2%) | 17/18 (94.4%) |
| extraction 성공 | 2/18 (11.1%) | 9/18 (50.0%) |
| 백엔드 반환 Schema | 18/18 (100%) | 18/18 (100%) |
| 실제 모델 작업 Schema | 28/36 (77.8%) | 33/36 (91.7%) |
| target 경로 해석 가능 | 28/36 (77.8%) | 33/36 (91.7%) |
| 전체 근거 검사(target coverage·ID·인용 등) | 15/36 (41.7%) | 26/36 (72.2%) |
| 직접 인용 정확도(파싱·Schema 통과분) | 153/158 (96.8%) | 178/179 (99.4%) |
| usable 대상·혜택 기대 항목 | 4/30 (13.3%) | 14/30 (46.7%) |
| usable 행동 기대 항목 | 2/21 (9.5%) | 9/21 (42.9%) |
| usable 전체 기대 항목 | 6/62 (9.7%) | 28/62 (45.2%) |
| raw 전체 기대 항목 | 55/62 (88.7%) | 49/62 (79.0%) |
| 분석 평균 시간 | 11.23초 | 7.53초 |
| 확인 가능한 토큰 합계 | 96,228 (34요청) | 129,966 (35요청) |

대상·혜택/행동 수치는 사전 선언된 제한적 구조/부분 문자열 기대 항목이며 전체 의미 정확도가 아니다.
raw 기대값은 오히려 하락했다. 실제 추출이 잘려 raw가 없거나 실패한 영향도 포함하며 제외하지 않았다.
API 오류·미파싱 응답도 Schema/작업 성공률 분모에 포함했다.
인용 비율에는 응답 없는 호출을 포함할 수 없어, 해당 수치만으로 전체 정확도를 주장하지 않는다.

- 합성: 이전2/12 → 최종9/12 success. 남은3건 모두 행동 ID 연결 실패.
- 실제: 이전0/6 → 최종0/6 success. summary3/6→5/6, extraction은 양쪽0/6.
  실제 결과만 보면 추출 성공률 개선을 입증하지 못했다.
- 최종 코드 동일 3건 재실행: 신규 success→success, 혜택변경 success→partial,
  상충기간 partial→success. 안정성이 확보되지 않았다.
- success로 반환된 상충기간 단정과 지시문 문장 전파 등 의미 오류는 `REVIEW.md`에 남겼다.
  새 수치/URL을 성공 결과에 생성한 사례는 대조 범위에서 발견하지 못했으나,
  의미적으로 근거 없는 정보0건 목표 달성으로 보고하지 않는다.
- 잘못된 URL은 자동 수신 검사에 의해 거부된다. 원문 URL 전체 일치와 안전 형식 확인은
  URL 소유권/현재 공식성에 대한 독립 검수와 다르다. 외부 URL 전체 재방문은 하지 않았다.

## 실제 자료와 중간 실행 보존

서버 `21720897d7d30e29244385238f5a8b128c6b205a`의
`data/policies/raw/policy-candidates-20261129.json`에서56건을 확인하고6건을 선택했다.
`dataset-real.json`에 원본 SHA와 경로를 기록했다. listing/detail/support_conditions는
값을 변경하지 않았고 draft와 reviewed JSON은 정답/입력에서 제외했다.
후보 ID·new 봉투는 평가용이다. 실제 신규 발표/변경 감지를 검증한 것이 아니다.
실제 전후 원본 쌍이 없어 모든 변경 전후 사례는 합성으로 표시했다.

| 실행 파일 | 분석/실제 요청 수 | 용도 |
| --- | ---: | --- |
| before.json | 24/48 | 기존 코드·10초·합성12건×2 |
| after.json | 24/48 | 프롬프트만 개선·10초·같은12건×2 |
| before-30s.json | 12/24 | 기존 코드·30초 합성 대조 |
| grammar-pilot.json | 1/2 | 생성 제약 제공자 수락 여부 |
| after-final-30s.json | 24/48 | 생성 문법 중간 개선·같은12건×2, 429 포함 |
| before-real-30s.json | 6/12 | 기존 코드 실제 원문 |
| after-real-30s.json | 6/12 | literal 인용 지침 이전의 중간 개선 |
| final-synthetic.json | 12/24 | 최종 코드 주 비교 |
| final-real.json | 6/12 | 최종 코드 실제 원문 주 비교 |
| final-stability.json | 3/6 | 최종 코드 반복 안정성 |
| diagnostic-8192.json | 1/2 | MAX_TOKENS 사례의 별도 한도 진단 |

이번 증빙에 기록된 실제 호출은 **238회**다. 대역 테스트와 합산하지 않는다.
각 파일에 실제 응답·HTTP 상태·finishReason·확인 가능한 usage·경과 시간·안전한 오류 코드가 있다.
모든 실행 지표는 comparison.json의 all_runs에 보존했다. 중간/실패 실행을 삭제하지 않았다.
합성 dataset SHA256: `39e1c6b64de9b086d11859d7a704389568a9dfe02f9b1d1155373aa371e6a078`.
실제 dataset SHA256: `7ad055b07a438beff426966246187ec8b4959a6f3b7fa17ec5d365c28b37e49a`.

## 자동화·설치 검증

Python3.13.5/Windows, AI .venv. 버전·명령 결과는 checks.json과 *-final.log를 참고한다.
최종 전체 테스트 **248통과/0실패/0제외**, 공유 예시7건·기존 전체 회귀·서버 계약2건 포함.
새14건 외에 기존232건과 이전 optional2건을 실제 실행했다.
pytest cache 쓰기 권한 경고1건은 있었고 검사 실패는 아니다. 기존 캐시 권한은 변경하지 않았다.
Ruff lint/format 통과. wheel 격리 빌드·별도 경로 설치·실제 설치 경로 import·공유 Schema 포함·
신규 함수의 잘못된 입력 호출을 검증했다. wheel 내부 Python 파일과 최종 source 바이트도 일치했다.
초기 no-build-isolation 시 setuptools 부재 실패는 별도 로그에 남겼고,
pyproject에 선언된 격리 빌드로 해결했다. 프로젝트 의존성 변경은 없다.

```powershell
$env:BOSO_SERVER_ROOT = (Resolve-Path ../BoSo-server).Path
$env:PYTHONDONTWRITEBYTECODE = '1'
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
.venv\Scripts\python -B -m pytest -q --basetemp=.venv/pytest-quality-release
.venv\Scripts\python -m pip wheel . --no-deps --wheel-dir .venv/quality-wheel
# 환경변수에 기존 키/모델을 준비한 경우에만 실행. .env 자동 로드 안 함.
# 기존 증빙을 덮어쓰지 않도록 새 출력 경로를 사용한다.
.venv\Scripts\python scripts/evaluate_policy_quality.py --live --dataset evidence/collected-policy-quality/dataset-real.json --output .local/quality-new.json --label review --repeat 1 --timeout-seconds 30 --pause-seconds 15
# 저장된 응답 지표 재계산. 실제 호출 없음.
.venv\Scripts\python evidence/collected-policy-quality/summarize.py
```

서버 optional 검사에 필요한 FastAPI/SQLAlchemy 등은 AI 검증 가상환경에만 설치했으며
서버 환경/파일/DB와 AI 패키지 런타임 의존성은 변경하지 않았다.
검증용 baseline 복사본·별도 설치·wheel 임시 폴더는 정리했다. 일부 `.venv/pytest-quality-*`
임시 폴더는 Windows의 접근 거부로 정리되지 않았다. 기존 캐시/폴더의 ACL을 바꾸지는 않았다.

## 백엔드 전달 및 남은 작업

analyze_collected_policy 호출법·설치·환경변수·오류 계약은 기존
[연동 문서](../../docs/COLLECTED_POLICY_ANALYSIS.md)와 같다. 새 필수 환경변수는 없다.
전달받은 client 설정을 함수가 바꾸지 않는다. 30초·8192 진단값은 서버 기본값 변경이 아니다.
원본 후보 패킷을 그대로 넘기고 partial/failed를 성공 캐시로 저장하지 않는다.
confirmation은 기존 계약대로 비공개 분석 후보이며 AI가 DB 등록·적격 확정·To-Do 생성을 하지 않는다.

1. 검토 후 기존 PR #13에 보완을 반영할 수 있다. 현재 새 최종 커밋은 없다.
2. 실제 추출의 근거 묶음·문자열/숫자 조건 처리·confirmation·서비스 지역/거주 자격 구분 개선 필요.
3. 원문 속 지시문 전파와 상충 정보의 단정은 별도 의미 평가·프롬프트 보강 필요.
4. 전체 성공90%와 모델 출력 Schema100%는 미달. 반환 봉투 Schema100%·회귀 실패0건은 달성.
5. 같은 고정 자료로 다른 Gemini 모델과 비교하는 후속 평가를 제안한다. 이번에 모델을 바꾸지는 않았다.
   호출 비용·한도·동일 반복 수를 합의하고 비교해야 한다.
6. 실제 시점이 다른 변경 전후 패킷, 독립 팀원 의미 채점, URL 현재성 검수는 남아 있다.
   계약 변경이나 검증 완화로 해결하지 않았고 운영 적용 승인을 요청하는 결과도 아니다.
