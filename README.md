# agent-hub

tmux 기반 AI CLI 세션 관리자 (v0.1.0)

한국어 | [English](README.en.md)

Claude Code / Codex CLI 세션 여러 개를 한 화면에서 관리하는 tmux 기반 허브입니다.
왼쪽 사이드바에서 세션을 고르면 오른쪽에 그 세션이 열리고, 상태, 토큰, 한도 사용량을 한눈에 볼 수 있습니다.

<p>
  <img src="docs/sidebar.svg" alt="사이드바" height="520">
  <img src="docs/usage.svg" alt="사용 현황" height="520">
</p>

화면 예시는 모두 가상의 데모 데이터로 만든 것입니다 (`scripts/screenshots.py`).

> **주의**: 실험적인 프로젝트입니다. 동작이나 기능이 예고 없이 바뀔 수 있고, 아무런 보증 없이 있는 그대로 제공됩니다. 사용 중에 생기는 문제(데이터 손실, 토큰과 비용 사용, 세션 종료 등)는 모두 사용자 책임입니다.

이 저장소는 소스 코드, 실행 스크립트와 사용 문서를 제공합니다.

## 목차

- [주요 기능](#주요-기능)
- [요구사항](#요구사항)
- [설치](#설치)
- [사용법](#사용법)
- [사이드바 키](#사이드바-키)
- [화면](#화면)
- [프로필](#프로필)
- [자동화용 명령](#자동화용-명령)
- [동작 방식](#동작-방식)
- [개발](#개발)
- [소스 구성](#소스-구성)
- [제한 사항](#제한-사항)
- [변경 이력](#변경-이력)
- [관련 문서](#관련-문서)

## 주요 기능

- Claude Code와 Codex CLI 세션을 한 화면에서 열고 전환합니다.
- 세션 상태, 활동 타임라인과 여러 세션의 출력을 확인합니다.
- 토큰 사용량, 플랜 한도와 API 기준 추정 비용을 보여줍니다.
- 프로필별로 새 세션을 만들고 지난 대화를 이어서 실행할 수 있습니다.
- 명령행에서 세션을 생성하고 입력 전송, 출력 조회와 종료를 할 수 있습니다.

## 요구사항

- macOS 또는 Linux
- `tmux` 3.2 이상 (팝업 화면에 필요)
- Python 3.10 이상 (3.14에서 테스트). macOS 기본 `python3`는 3.9라서 쓸 수 없습니다. `python3 --version`으로 확인하세요.
- `claude` 또는 `codex` CLI
- `zsh`는 선택 사항입니다. 있으면 셸 별칭에서 프로필을 자동으로 찾습니다 (아래 [프로필](#프로필) 참고).

## 설치

```sh
git clone https://github.com/sarcio/agent-hub.git
cd agent-hub
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

어디서든 실행하려면 `bin/agent-hub`를 PATH에 있는 폴더에 링크합니다.

```sh
mkdir -p ~/.local/bin
ln -s "$PWD/bin/agent-hub" ~/.local/bin/agent-hub
```

`agent-hub --version`이 안 되면 `~/.local/bin`이 PATH에 없는 것입니다. 셸 설정 파일에 `export PATH="$HOME/.local/bin:$PATH"`를 추가하세요. 링크 없이 `bin/agent-hub`로 직접 실행해도 됩니다.

업데이트는 `git pull` 후 `.venv/bin/pip install -r requirements.txt`입니다. 허브를 다시 실행하면 사이드바가 새 코드로 바뀌고 세션은 유지됩니다.

## 사용법

    agent-hub                # 허브 열기 (이미 있으면 다시 붙기, 사이드바는 새 코드로 재시작)
    agent-hub new            # 현재 디렉터리를 claude 세션으로 등록
    agent-hub new codex ~/proj
    agent-hub new claude . -- --chrome   # 추가 옵션은 -- 뒤에
    agent-hub profiles       # 감지된 프로필 목록
    agent-hub stop           # 허브와 모든 세션 종료
    agent-hub --version

허브를 다시 실행해도 돌고 있는 세션은 그대로 유지됩니다.

## 사이드바 키

한글 입력 상태에서도 같은 자리의 키로 동작합니다.

| 키 | 동작 |
|---|---|
| `↑` `↓` / `k` `j` | 이동 |
| `⏎` / 더블클릭 | 세션 열기, 지난 대화는 이어하기 |
| `n` | 새 세션 |
| `x` | 세션 닫기 (대화는 지난 대화에 남음) |
| `r` | 이름 바꾸기 |
| `a` | 어드민(AI) 세션 열기 |
| `o` / `F4` | 전체 현황 |
| `t` / `F3` | 활동 타임라인 |
| `v` / `F5` | 라이브 피드 |
| `u` / `F6` | 사용 현황 |
| `q` | 나가기 (세션은 계속 실행) |
| `Q` / `Ctrl+Q` | 허브 종료 |
| `F2` / `Ctrl+\` | 세션에서 사이드바로 복귀 |

## 화면

### 사이드바
- **실행 중**: 세션마다 이름과 상태, 경로, 프로필과 모델, 누적 토큰, 컨텍스트 사용률, 경과 시간.
- **지난 대화**: 닫은 대화의 첫 프롬프트와 경로. `⏎`로 이어서 합니다.
- **플랜 사용량**: 프로필별 5시간/주간 한도 사용률과 리셋 시각. `~`는 30분 넘게 갱신이 없다는 뜻입니다.

상태는 네 가지입니다: `●` 작업 중, `◆` 입력 대기, `✓` 완료/대기, `✗` 종료됨.

### 새 세션 (`n`)
프로필, 디렉터리, 모델, 실행 옵션, 이름을 정합니다.
디렉터리는 직접 입력하거나 **폴더 찾아보기**(`Ctrl+O`)로 고릅니다.

| 키 | 폴더 찾아보기 동작 |
|---|---|
| `⏎` / `→` | 폴더 안으로 |
| `←` / `⌫` | 상위 폴더로 |
| `s` | 지금 폴더 선택 |
| `~` | 홈으로 |
| `h` | 숨김 폴더 보기/숨기기 |
| `/` | 이름으로 검색 (`⏎`로 목록 이동, `Esc`로 검색 지우기) |
| `Esc` | 취소 |

### 전체 현황 (`o` / `F4`)
모든 세션을 입력 대기 → 작업 중 → 완료/대기 순으로 묶어 보여줍니다.
세션마다 최근 출력 활동 막대와 터미널 마지막 출력 2줄이 실시간으로 갱신됩니다. `⏎`로 그 세션을 엽니다.

![전체 현황](docs/overview.svg)

### 활동 타임라인 (`t` / `F3`)
세션별 작업, 대기, 유휴 상태를 시간 순으로 보여줍니다. `1` `2` `3`으로 1시간, 6시간, 24시간을 고릅니다. 기록은 48시간까지 남습니다.

![활동 타임라인](docs/timeline.svg)

### 라이브 피드 (`v` / `F5`)
모든 세션의 새 출력 줄이 전체 화면으로 흘러갑니다. 아래에는 세션별 활동 막대가 있습니다.

![라이브 피드](docs/live.svg)

### 사용 현황 (`u` / `F6`)
최근 14일의 토큰 사용 기록입니다: 일별(모델별 색), 모델별 비중, 프로젝트별 상위(7일), 오늘 시간대별, 그리고 지금 일하는 세션.
토큰은 입력 + 출력 + 캐시 쓰기 합계입니다. `r`로 다시 집계합니다.

**비용**은 토큰 수에 API 정가를 곱한 추정치입니다. 구독 플랜은 토큰당 과금이 아니므로 실제 청구액과 다릅니다.

- Claude 모델 단가는 `hub/prices.py`에 들어 있습니다 (2026-11 기준 Anthropic API 정가, 캐시 읽기와 쓰기 포함).
- 단가가 없는 모델(Codex 등)은 비용에서 빠지고 화면에 "단가 없음"으로 표시됩니다.
- 단가를 추가하거나 바꾸려면 `~/.agent-hub/prices.json`을 만듭니다. 단위는 100만 토큰당 USD이고, 키는 모델 ID의 앞부분입니다.

```json
{"gpt-5": {"in": 1.25, "out": 10, "cache_read": 0.125}}
```

## 프로필

프로필은 "어떤 CLI를 어떤 환경으로 실행할지"입니다. 기본으로 `claude`, `codex`가 있습니다.

zsh가 있으면 허브가 `zsh -ic alias`로 셸 별칭을 읽어, `claude`나 `codex`를 실행하는 별칭을 프로필로 추가합니다. 예를 들어 `alias work='CLAUDE_CONFIG_DIR=~/.claude-work claude'`가 있으면 `work` 프로필이 생깁니다. 읽은 결과는 `~/.agent-hub/profiles.json`에만 저장됩니다. zsh가 없으면 기본 프로필만 쓰고, 같은 파일의 `"custom"` 항목에 직접 추가할 수 있습니다.

## 자동화용 명령

어드민 세션이나 스크립트에서 다른 세션을 다룰 때 씁니다.

    agent-hub list                       # 세션 목록과 상태
    agent-hub tail <세션> [줄수]          # 세션의 최근 출력
    agent-hub send <세션> <텍스트>        # 세션에 입력 보내기
    agent-hub spawn [--profile P] [--name N] [--cwd D] [-- 옵션]
    agent-hub history [시간]             # 텍스트 타임라인
    agent-hub close <세션>
    agent-hub rename <세션> <이름>
    agent-hub show <세션>
    agent-hub admin-profile [프로필]     # 어드민이 쓸 프로필 보기/바꾸기

## 동작 방식

- **상태**: Claude는 hooks로 받습니다. `--settings`로 주입하므로 전역 설정은 바꾸지 않습니다. Codex는 화면 변화로 추정합니다.
- **토큰**: `~/.claude/projects/**/<uuid>.jsonl`, `~/.codex/sessions/**/rollout-*.jsonl`을 읽습니다.
- **플랜 사용량**: Claude는 허브가 주입하는 statusLine 훅에서 받고(기존 상태줄은 그대로 이어서 실행), Codex는 대화 파일의 rate_limits에서 읽습니다.
- **데이터**: 모두 `~/.agent-hub/`에 저장합니다 (`AGENT_HUB_HOME`으로 변경 가능). 전용 tmux 소켓 `agenthub`를 써서 기존 tmux와 분리됩니다.
- 대화 로그는 읽기만 하고, 인증 정보는 읽거나 저장하지 않습니다.

## 개발

```sh
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -t .   # 테스트
PYTHONPATH=. .venv/bin/python scripts/screenshots.py               # README 화면 예시 다시 만들기
```

테스트는 임시 데이터 폴더에서 돌고 실제 `~/.agent-hub`는 건드리지 않습니다.

버전은 `0.x.y`입니다. 0.x 동안에는 동작과 명령이 예고 없이 바뀔 수 있습니다. 버전은 `hub/__init__.py`에 있고 릴리스마다 `v0.x.y` 태그를 붙입니다.

## 소스 구성

| 경로 | 내용 |
|---|---|
| `bin/agent-hub` | 가상환경의 Python으로 실행하는 시작 스크립트 |
| `hub/__init__.py` | 현재 버전 |
| `hub/__main__.py`, `hub/core.py` | 명령행 진입점, 세션과 프로필 관리 |
| `hub/sidebar.py`, `hub/overview.py`, `hub/timeline.py`, `hub/live.py` | 사이드바와 활동 화면 |
| `hub/fx.py` | 화면들이 함께 쓰는 스피너, 스파크라인과 활동 샘플러 |
| `hub/hook.py` | Claude의 세션 상태와 플랜 한도를 받는 훅 |
| `hub/stats.py`, `hub/usage.py`, `hub/prices.py` | 토큰 집계, 사용 현황과 비용 계산 |
| `tests/` | 단위 테스트 |
| `scripts/screenshots.py`, `docs/` | 데모 데이터 기반 화면 생성 스크립트와 SVG 이미지 |

## 제한 사항

- 실험적인 0.x 버전으로, 동작과 명령이 예고 없이 바뀔 수 있습니다.
- Codex 상태는 화면 변화로 추정하므로 실제 상태와 다를 수 있습니다.
- 토큰과 플랜 사용량은 CLI가 남기는 로그와 훅에 의존합니다. CLI의 기록 형식이 바뀌면 집계에 영향을 줄 수 있습니다.
- 비용은 API 단가 기준 추정치이며 구독 요금이나 실제 청구액과 다릅니다. 단가가 없는 모델은 비용 집계에서 제외됩니다.
- 플랜 사용량은 실시간 값이 아닐 수 있습니다. 마지막 갱신 후 30분이 지나면 `~`로 표시합니다.
- macOS와 Linux를 대상으로 하며 Python 3.14에서 테스트했습니다.

## 변경 이력

버전별 변경 내역은 [RELEASE_NOTES.md](RELEASE_NOTES.md)에 있습니다. 현재 버전은 `hub/__init__.py`와 `agent-hub --version`으로 확인할 수 있습니다.

## 관련 문서

- [English README](README.en.md)
- [릴리스 노트](RELEASE_NOTES.md)
- [MIT 라이선스](LICENSE)
