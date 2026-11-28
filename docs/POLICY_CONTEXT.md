# 정책 입력 준비

`prepare_policy_context`는 검수된 백엔드 정책 스냅샷의 필요한 필드를 분리한다. 정책을 수집하거나 공식 여부를 판정하지 않으며, 입력 URL을 열지 않는다.

```python
from boso_ai.policy_context import prepare_policy_context

context = prepare_policy_context(
    reference_date="2026-11-29",
    policy=current_snapshot,
    previous=previous_snapshot,  # 없으면 None 또는 생략
)
```

- `policy`와 `previous`는 백엔드 내부 `PolicySnapshot`을 사전으로 변환한 값이다. Pydantic 객체는 호출 측에서 `model_dump()`로 변환한다. UUID·date 객체와 JSON 문자열 형식을 모두 지원한다. 공개 API의 `PolicyDetail`에는 is_example이 없으므로 직접 전달하지 않는다.
- 필수 데이터: policy_id, version_id, policy_key, version, title, content, effective_from, is_example, sources. effective_until은 없거나 null이면 종료일 미정이다.
- sources는 백엔드 출처 구조를 사용한다. 원문·출처 키·URL·확인일·이용 확인 정보를 보존한다. reuse_confirmed가 true라는 입력을 요구하지만 이 값의 진실성을 자동 검증하지 않는다.
- 원문은 공백·줄바꿈까지 보존한다. summary·eligibility·actions·검수 담당·사용자 데이터 등은 이 모듈의 출력에 넣지 않는다. 조건 판정이나 기존 챗봇 payload를 대체하는 모듈이 아니다.
- 이전 자료는 같은 정책의 더 낮은 버전이어야 한다. 바로 직전 버전 선택은 백엔드 책임이며 이 모듈이 검색하거나 보완하지 않는다.
- 기준일은 그대로 보존한다. 미래·과거·종료 정책의 조회 여부와 대상 판정은 백엔드가 결정한다.
- 잘못된 입력은 `PolicyContextError`를 발생시킨다. 메시지는 필드와 오류 종류만 포함한다. HTTP 오류 변환은 연동 단계에서 결정한다.

## 샘플과 검증

`tests/fixtures/policy_context.example.json`은 직접 작성한 가상 자료다. 실제 정책이나 백엔드 등록 파일이 아니다. 예시는 `allow_examples=True`를 명시해야 통과하며 기본 호출에서는 차단된다.

테스트는 이전 버전·원문·출처 보존, 첫 버전, 백엔드 Python 값, 원문 누락·잘못된 날짜·출처 누락·중복·이용 미확인·다른 정책 버전 입력을 확인한다. 공식 정책 원문 확보와 사실 검수, 실제 백엔드 실행 연동은 아직 수행하지 않았다.

기준: [백엔드 정책 스키마](https://github.com/BoSo-dev/BoSo-server/blob/56776dcddaab51ec58b63c56f929f4c34a68187a/app/modules/policies/schemas.py), [AI 연동 명세](AI_CONTRACTS.md).
