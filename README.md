# agent-hub

Claude / Codex CLI 세션을 한 화면에서 관리하는 tmux 기반 허브.

    bin/agent-hub            # 허브 열기 (이미 있으면 다시 붙기)
    bin/agent-hub new        # 현재 디렉터리를 claude 세션으로 등록
    bin/agent-hub new codex ~/proj
    bin/agent-hub new claude . -- --chrome   # 추가 옵션은 -- 뒤에 (n 창에서는 '실행 옵션' 칸)
    bin/agent-hub stop       # 허브/모든 세션 종료

허브 안 키: `n` 새 세션 · `⏎` 열기 · `x` 종료 · `r` 이름 · `q` 나가기(세션 유지) · `F2`/`Ctrl-\` 사이드바로 복귀

- 상태: Claude는 hooks(`--settings`로 주입, 전역 설정 불변), Codex는 화면 변화로 추정
- 토큰: `~/.claude/projects/**/<uuid>.jsonl`, `~/.codex/sessions/**/rollout-*.jsonl`
- 데이터: `~/.agent-hub/` (전용 tmux 소켓 `agenthub` 사용 — 기존 tmux와 분리)

## 사이드바 정보
- 카드: 상태 · 프로필 · 생성 시각 · 경로 · 누적 토큰/컨텍스트 · **모델별 누적 토큰**(세션 중 모델을 바꿔도 구분)
- 하단 **플랜 사용량**: 프로필별 5h/7d 한도 사용률. Claude는 허브가 주입하는 statusLine 훅(기존 상태줄은 그대로 이어서 실행), Codex는 대화 파일의 rate_limits에서 읽음. `~`는 30분 넘게 갱신 없음.
