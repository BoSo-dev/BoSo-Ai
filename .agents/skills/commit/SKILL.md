---
name: commit
description: BoSo AI 변경을 검토하고 범위별 Git 커밋을 작성한다. 사용자가 커밋을 요청했을 때 사용한다.
---

# 커밋

1. status, 현재 브랜치, diff를 확인해 이번 변경과 기존 사용자 변경을 구분한다.
2. AGENTS.md에 따른 검사를 실행하고 실패를 해결한다. 문서만 바뀌면 코드 검사는 생략 가능하다.
3. 기존 스테이징을 먼저 확인하고 보존한다. 관련 파일만 경로를 지정해 stage하며, 같은 파일에 다른 작업이 섞였으면 hunk 단위로 선별한다. 비밀 값·실사용자 데이터·관계없는 참고 파일은 제외한다.
4. `git diff --cached --check`와 `git diff --cached`로 커밋 대상을 확인한다.
5. `<type>(<scope>): <한국어 설명>`으로 이번 변경만 커밋한다. 기존의 관계없는 staged 변경이 있으면 인덱스를 보존하며 커밋 대상을 격리하고, 안전하게 분리할 수 없으면 그 커밋을 중단하고 이유를 알린다. scope는 생략 가능하며 type은 feat, fix, docs, refactor, test, chore 중 선택한다.
6. 해시와 남은 변경을 보고한다. push·PR·amend·강제 push는 커밋 요청에 포함된 것으로 간주하지 않는다.

예: `chore(setup): AI 개발 환경과 에이전트 지침 구성`

메시지 형식은 팀 규칙이다. 공식 참고: https://git-scm.com/docs/git-commit
