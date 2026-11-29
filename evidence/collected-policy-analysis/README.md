# 2단계 구현·검증 증빙

검증일: 2026-11-29. 브랜치 `feat/collected-policy-analysis`, AI 기반 커밋 `3f22a93`.
검증 당시 구현은 **미커밋** 상태였으며 게시된 구현 커밋은 PR을 따른다.
최종 파일별 SHA-256은 `implementation-manifest.json`,
각 모델 실행 당시 코드 SHA-256은 각 live JSON의 source_sha256을 따른다.
계약 기준은 서버 `969a305ccbb045afd311f966ddddec386fb1f807`이다.

## 구현 위치와 호출

| 파일 | 책임 |
| --- | --- |
| src/boso_ai/collected_context.py | 전체 입력 검사, 후보 선택, ID·원본/정규화 해시 대조, 깊은 복사·크기 제한 |
| src/boso_ai/collected_analysis.py | 모델 지침, 독립 두 작업, success/partial/failed, 고정 오류·버전·메타데이터 |
| src/boso_ai/collected_validation.py | 공유 Schema, ModelEvidence 형태, JSON Pointer·인용·범위·수치·기간·행동 검증 |
| src/boso_ai/llm_client.py | 기존 네트워크·시간 제한·오류 처리를 공유하는 구조화 JSON 호출 |
| src/boso_ai/backend.py | analyze_collected_policy 및 결과 모델 공개 |
| scripts/evaluate_collected.py | 합성 계약 사례의 dry-run/실제 모델 평가 및 증빙 보존 |
| tests/test_collected_analysis.py | 신규 자동화 검증 54건 |

입력·출력과 필수 환경변수·설치·서버 연결·전체 오류 계약은
[백엔드 전달 문서](../../docs/COLLECTED_POLICY_ANALYSIS.md)를 따른다.
기존 인터페이스를 유지하며 서버·프론트·DB를 변경하지 않았다.

## 테스트 목적·기준·결과

`verification.txt`는 마지막 전체 검사 명령·stdout/stderr·종료 코드의 실제 기록이다.

| 항목 | 결과 |
| --- | --- |
| Ruff lint / format | 통과, Python 파일 28개 format 확인 |
| 전체 pytest | **232 통과, 0 실패, 2 제외** |
| 신규 테스트 | 54개 통과; 기존 178개 회귀 유지 |
| 제외 이유 | BOSO_SERVER_ROOT 미설정으로 형제 서버 선택 계약 테스트 2개 제외 |
| 공유 예시 | 공식 합성 JSON 예시 7개 모두 Schema + FormatChecker 통과, 성공 작업 원문 근거 대조 |
| 패키지 | wheel 생성·공유 Schema 포함·저장소 밖 설치 패키지 import 확인 |

대역은 실제 Gemini HTTP 대신 urllib opener만 교체한다. 서버/DB·제공자를 대체한 결과를
실제 서비스 통합 완료로 보고하지 않는다. 기본 pytest에서는 실제 HTTP 요청을 차단한다.

| 요청된 검증 | 증빙 테스트 |
| --- | --- |
| TC01·02 신규/변경 | test_new_changed_and_insufficient_information, 공유 예시 |
| TC03 지원 대상 변경 | test_target_age_change_keeps_before_after_evidence |
| TC04·05 혜택/신청 기간 | changed_policy 공식 합성 입력·기대값·대역 출력; 근거/날짜 거부 사례 |
| TC06·07 신청/확인 | new_policy의 application/confirmation 및 기한·근거 검사 |
| TC08 정보 부족·상충 | insufficient_information, test_conflicting_or_relative_period_remains_unknown |
| TC09·10 출처·근거 없는 행동 | 잘못된 인용/side/path/target/출처/수치/URL/기한/근거 ID·행동 키 거부 |
| TC11 제공자 실패 | timeout/400/429/403·잘못된 JSON·일반 예외의 고정 오류와 독립 실행 |
| TC12 입력 | 버전/ID/해시/중복/counts/unchanged/baseline/NaN/누락/크기 제한 |
| TC13 부분·전체 실패 | partial 보존, failed/not_run, 두 작업 요청 각 1회 제한 |
| TC14 회귀 | 전체 232개 통과 중 기존 178개 |
| TC15 공유 계약 | 7개 예시 Schema/형식·해시·인용·날짜·URL 대조 |

실제 테스트 입력·기대 출력은 `tests/fixtures/policy-ai-analysis-v1.examples.json`에 있으며,
대역의 변형 입력과 기대 오류는 각 테스트 안에 명시했다. 실제 모델 입력·출력은 아래 JSON에 있다.

## 실제 Gemini 평가 — 합성 자료

모델은 `.env`에서 준비한 `gemini-3.5-flash-lite`. 각 작업 최대 1회이고 분석 함수 내
재시도는 없다. 평가 도구 밖에서 해당 프로세스에 허용된 설정만 주입했으며 키는 기록하지 않았다.
이 평가에서 **실제 정책의 Gov24 API를 수집하거나 공식 정책을 분석한 것은 아니다.**

| 실행 파일 | 목적·결과 |
| --- | --- |
| live-initial.json | 최초 실제 호출: 세 사례 모두 partial, 실패 자료를 성공으로 남기지 않음 |
| live-diagnostic.json | 신규 1건 재현: 날짜 leaf target 누락 확인 |
| live-final.json | 날짜 지침 보완: 신규 success, 변경/정보 부족 partial |
| live-verified.json | 조건 근거·target 접두사 보완: 신규/정보 부족 success, 변경 partial |
| live-release-check.json | 변경 설명 target 보완: 신규/정보 부족 success, 변경의 근거 ID 중복으로 partial |
| live-acceptance.json | ID 유일성 지침 보완: 정보 부족 success, 신규/변경 partial |
| live-current-source.json | 마지막 모델 실행: **신규 partial, 변경 partial, 정보 부족 success** |

각 파일은 실제 입력·고정 기대값·실제 반환값을 함께 보존한다. 후반 실행은 합성 모델 응답과
근거 검사 진단도 포함한다. 제공자 오류 원문·API 키·실사용자 데이터는 기록하지 않는다.
파일명에 final/acceptance가 있어도 최종 품질 합격을 뜻하지 않는다. 시간순 전체 이력을
보존했으며 마지막 실행과 실패 사실을 숨기지 않는다.

전체 모델 실행은 16건의 사례에 32회 요청 후, 마지막 3건에 6회 추가 요청으로
**합계 19건 사례·38회 작업 요청**이다. 이는 함수 내 자동 재시도가 아니라 개발 중
지침 보완에 따른 명시적인 별도 실행이다.

### 결과에서 확인한 정상 사례

- 신규 success 사례: 월 10,000원 혜택과 신청 2026-11-29~2026-12-10을 구분하고,
  application 신청 행동과 confirmation 거주 조건 확인을 함께 추출했다.
  확인 행동의 due_date는 null로 유지했다. `live-verified.json` 등을 참고한다.
- 변경 요약: 10,000원→20,000원과 신청 종료 12-10→12-15를 before/after 인용으로 구분했다.
  추출 작업이 실패하면 요약만 남기고 최상위 partial을 반환했다.
- 정보 부족: 혜택·나이·기간을 새로 만들지 않고 null/빈 배열·추가 확인을 반환했다.
  마지막 실행에서는 두 작업 모두 통과했다.

### 오류와 해결·미해결 사항

1. 날짜 부모 target만 생성: 정확한 날짜 leaf target 예를 지침에 추가했다.
2. /data/summary처럼 잘못된 접두사: data 내부 기준임을 명시했다.
3. 조건 값은 채웠지만 근거 범위 누락: /eligibility 근거 범위를 명시했다.
4. 변경 설명의 근거 누락·근거 ID 중복: 설명 target과 유일 ID 작성 지침을 추가했다.
5. **아직 미해결:** 실제 모델의 근거 target 작성이 일관되지 않다. 마지막 신규/변경의
   추출은 거부됐고 partial을 반환했다. 자동 근거 검사를 완화하거나 응답을 보정해 통과시키지 않았다.

## 한계와 운영 전 작업

- **구현·대역 검증 완료와 모델 품질 승인 전 상태를 구분한다. 운영 자동 게시에 사용하면 안 된다.**
- JSON 구조·직접 인용·수치·날짜·URL 일치가 의미적 사실성·공식성·권한 승인을 보장하지 않는다.
- 상충 원문의 판별, 세부 지역·소득·예외, 행동 종류·기한의 의미는 사람의 교차 검수가 필요하다.
- 안전한 거부를 우선해 표현에 따른 거짓 음성이 가능하다. 모델 응답 안정화가 남았다.
- 최종 모델 실행 후 추가한 상대 기한 검토 강제·전체 envelope 일관성 검사는 자동화로 검증했다.
  각 실행 파일은 당시 코드 해시를 보존하므로 최종 manifest와 일부 해시가 다르다.
- 실제 Gov24 수집 원문을 만족하는 파일은 이 AI 작업에서 확보하지 않았다. 서버의 검수된
  K-패스 등록 JSON은 수집 raw 계약이 아니므로 거꾸로 가상 raw를 만들어 실정책 검증이라고 하지 않았다.
- 실제 Gemini+실정책 raw, 운영 DB, 서버 고정 패키지 연결, 브라우저·배포 검증은 미실행이다.
- 서버는 독립 검증·비공개 저장·중복 분석 방지·시도 이력·재시도·최신성 검사·승인/게시를 구현해야 한다.
  confirmation은 현재 공개 모델로 kind를 버려 저장하지 않는다.
- 이 증빙을 수집한 검증 단계에서는 커밋·push·PR·배포를 수행하지 않았다. 이후 게시 여부는 PR을 따른다.
