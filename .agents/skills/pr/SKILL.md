---
name: pr
description: BoSo AI 브랜치의 변경과 검증 결과로 GitHub PR을 준비하거나 생성한다. 사용자가 PR 작성·생성을 요청할 때 사용한다.
---

# PR

1. 현재 브랜치, 대상 저장소, 기준 브랜치를 확인한다. 기본 기준은 develop이다.
2. 기준 브랜치와의 커밋·diff를 읽는다. 미커밋 변경은 PR에 포함되지 않는다.
3. AGENTS.md 검사를 실행하거나 이미 실행한 결과를 사용한다. 실패·미실행·실제 모델 검증 여부를 명시한다.
4. `.github/pull_request_template.md`에 맞춰 한국어 제목·본문을 작성한다. 문제와 변경 후 동작, 검증, 남은 제약을 적는다.
5. 본문 작성 요청이면 초안을 전달한다. 원격 생성이 요청된 경우에만 push하고 같은 head/base의 PR 존재 여부를 확인해 생성 또는 갱신한다.
6. 지원하는 GitHub 도구를 우선 사용한다. CLI 사용 시 본문을 UTF-8 임시 파일에 쓰고 `gh pr create --base develop --head <브랜치> --title <제목> --body-file <파일>`로 전달한다.
7. PR URL과 검증 결과를 보고한다. merge·승인·배포는 PR 생성에 포함하지 않는다.

공식 참고: https://docs.github.com/en/pull-requests/how-tos/create-pull-requests/creating-a-pull-request
