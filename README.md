# BoSo AI

교통 정책 요약, 개인별 To-Do 후보 추출, 정책 기반 챗봇을 개발하는 레포입니다.
정책 입력 준비와 공통 Gemini 호출·요약/To-Do 후보 형식 검증을 구현했습니다.
정책 요약·To-Do 추출·챗봇 전용 프롬프트와 호출 진입점을 구현했습니다. 챗봇은 서버가
선택한 정책과 판정·최근 대화에서 답변 근거를 구성합니다.
백엔드 연동 어댑터와 실제 서버 계약 검증을 구현했으며, 형제 서버에는 AI 패키지 기반
챗봇 호출부가 적용되어 있습니다. 정책 요약·To-Do는 검수용 후보를 생성하며 자동 등록하지 않습니다.
공식 정책 품질 평가와 운영 배포 승인은 별도 확인이 필요합니다.

## 시작하기

Python 3.12 이상을 사용합니다. PowerShell 기준:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m boso_ai
```

macOS/Linux에서는 `.venv\Scripts\python` 대신 `.venv/bin/python`을 사용합니다.
기본 실행과 테스트에는 API 키가 필요 없습니다. 실제 모델 호출은 환경변수 설정과
`--live`가 필요하며 `.env`는 자동 로드하지 않습니다. 별도 웹서버는 추가하지 않습니다.

```powershell
.venv\Scripts\python -m boso_ai --input tests/fixtures/policy_context.example.json --allow-examples
```

위 명령은 가상 원문 입력만 검사하고 모델을 호출하지 않습니다. 실제 요약·To-Do 호출,
설정·오류·형식 검증 및 미검증 범위는 [공통 모델 호출 안내](docs/LLM_CLIENT.md)를 확인하세요.

## 검사

```powershell
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
.venv\Scripts\python -m pytest
```

GitHub CI도 같은 검사를 Python 3.12·3.14에서 실행하도록 구성했습니다.
추가로 배포용 wheel을 만들고 설치한 뒤 저장소 밖에서 import와 CLI 실행을 검사합니다.
이 검사는 API 키나 실제 모델 호출을 사용하지 않습니다.

## 협업

- [미검수 원본 분석 v1·백엔드 전달 안내](docs/COLLECTED_POLICY_ANALYSIS.md)
- [실제 모델 품질 개선·Gov24 평가 증빙](evidence/collected-policy-quality/REPORT.md)
- [정책 입력 모듈 사용법](docs/POLICY_CONTEXT.md)
- [정책 요약 사용법·검증 범위](docs/POLICY_SUMMARY.md)
- [To-Do 후보 추출 사용법·검증 범위](docs/POLICY_TODOS.md)
- [정책 챗봇 사용법·연동 경계](docs/POLICY_CHATBOT.md)
- [백엔드 연동·서버 적용 검토·검증](docs/BACKEND_INTEGRATION.md)
- [공통 모델 호출·결과 형식](docs/LLM_CLIENT.md)
- [회귀 평가·실행 결과·남은 품질 검수](docs/AI_EVALUATION.md)
- [배포 준비·정책 갱신·장애 대응](docs/AI_RELEASE.md)
- [에이전트 공통 지침](AGENTS.md)
- [커밋 스킬](.agents/skills/commit/SKILL.md): `$commit` 또는 커밋 요청
- [PR 스킬](.agents/skills/pr/SKILL.md): `$pr` 또는 PR 작성·생성 요청

스킬은 팀 공유를 위해 `.agents/skills`에 둡니다. 새 스킬이 표시되지 않으면 레포에서 새 Codex 세션을 시작합니다.
회원 인증·DB 저장·최종 정책 적용 판단·To-Do 완료 처리는 백엔드 범위입니다.

## 설정 근거

- [OpenAI AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md)
- [OpenAI Skills](https://learn.chatgpt.com/docs/build-skills)
- [Git commit](https://git-scm.com/docs/git-commit)
- [GitHub PR 생성](https://docs.github.com/en/pull-requests/how-tos/create-pull-requests/creating-a-pull-request)
- [Python pyproject.toml](https://packaging.python.org/en/latest/guides/writing-pyproject-toml/)

커밋 메시지 형식과 담당자 배정은 BoSo 팀 규칙이며 공식 문서의 필수 규칙은 아닙니다.
