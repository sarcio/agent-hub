# agent-hub 릴리스 노트 / Release notes

## v0.1.0 (2026-11-30)

### 한국어

- tmux 기반 Claude Code / Codex CLI 다중 세션 관리, 프로필 선택과 지난 대화 이어하기.
- 사이드바, 전체 현황, 활동 타임라인, 라이브 피드와 사용 현황 화면.
- 토큰 집계, 프로필별 플랜 사용량과 API 단가 기준 비용 추정. `prices.json`으로 단가 추가와 변경 지원.
- 새 세션의 폴더 찾아보기와 이름 검색.
- 세션 생성, 목록, 입력 전송, 출력 조회와 종료를 위한 자동화 명령.
- 전체 현황, 라이브 피드와 사용 현황의 tmux 조회를 백그라운드에서 실행.
- `--version`, 의존성 목록, 단위 테스트, 한국어와 영문 README와 데모 데이터 기반 화면 이미지 제공.

### English

- Manage multiple Claude Code / Codex CLI sessions in tmux, select profiles and resume past conversations.
- Sidebar, overview, activity timeline, live feed and usage dashboard.
- Token aggregation, plan usage per profile and API-price cost estimates, with price overrides through `prices.json`.
- Folder browsing and name search when creating sessions.
- Automation commands to create, list, send input to, inspect and close sessions.
- Background tmux polling for the overview, live feed and usage dashboard.
- `--version`, dependency list, unit tests, Korean and English READMEs, and screenshots rendered from demo data.

실험적인 0.x 버전으로 동작과 명령은 예고 없이 바뀔 수 있습니다. / This is an experimental 0.x release; behavior and commands may change without notice.
