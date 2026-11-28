# BoSo AI

교통 정책 요약, 개인별 To-Do 후보 추출, 정책 기반 챗봇을 개발하는 레포입니다.
현재는 개발 환경과 에이전트 작업 지침을 구성한 단계입니다.

## 시작하기

Python 3.12 이상을 사용합니다. PowerShell 기준:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m boso_ai
```

macOS/Linux에서는 `.venv\Scripts\python` 대신 `.venv/bin/python`을 사용합니다.
현재는 API 키 없이 실행됩니다. LLM 제공자와 웹 프레임워크는 미정입니다.

## 검사

```powershell
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
.venv\Scripts\python -m pytest
```

GitHub CI도 같은 검사를 Python 3.12·3.14에서 실행하도록 구성했습니다.

## 협업

- [정책 입력 모듈 사용법](docs/POLICY_CONTEXT.md)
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
