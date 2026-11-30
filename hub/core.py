"""Agent Hub core: tmux control, session store, status detection, token usage."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

PKG = Path(__file__).resolve().parent
HOME = Path(os.environ.get("AGENT_HUB_HOME", Path.home() / ".agent-hub"))
SOCKET = os.environ.get("AGENT_HUB_SOCKET", "agenthub")
HUB, AGENTS = "hub", "agents"
SIDEBAR_WIDTH = 38
CONF = HOME / "tmux.conf"
STORE = HOME / "sessions.json"
STATUS_DIR = HOME / "status"
CLAUDE_SETTINGS = HOME / "claude-hooks.json"

TMUX_CONF = f"""\
set -g mouse on
set -g remain-on-exit on
set -g status off
set -g escape-time 10
set -g focus-events on
set -g history-limit 50000
set -g default-terminal "tmux-256color"
set -g pane-border-style fg=colour238
set -g pane-active-border-style fg=colour46
set -g window-style "bg=colour236"
set -g window-active-style "bg=black"  # not "default": tmux layers this over window-style and ignores default
set -g pane-border-lines heavy
set -g pane-border-status top
set -g pane-border-format "#{{?pane_active,#[fg=colour16 bg=colour46 bold] ▶ #{{?#{{==:#{{pane_index}},0}},사이드바,세션}} · 입력 중 ,#[fg=colour244] ○ #{{?#{{==:#{{pane_index}},0}},사이드바 (F2 / 클릭),세션 (클릭 / 사이드바에서 ⏎)}} }}#[default]"
bind-key -n F3 display-popup -E -w 92% -h 85% -d "{PKG.parent}" "{sys.executable} -m hub timeline"
bind-key -n F4 display-popup -E -w 92% -h 85% -d "{PKG.parent}" "{sys.executable} -m hub overview"
bind-key -n F5 display-popup -E -w 100% -h 100% -d "{PKG.parent}" "{sys.executable} -m hub live"
bind-key -n F6 display-popup -E -w 92% -h 90% -d "{PKG.parent}" "{sys.executable} -m hub usage"
bind-key -n F2 select-pane -t {HUB}:main.0
bind-key -n 'C-\\' select-pane -t {HUB}:main.0
"""


# ---------------------------------------------------------------- tmux

def tmux(*args: str) -> str:
    HOME.mkdir(parents=True, exist_ok=True)
    if not CONF.exists() or CONF.read_text() != TMUX_CONF:
        CONF.write_text(TMUX_CONF)
    r = subprocess.run(
        ["tmux", "-L", SOCKET, "-f", str(CONF), *args],
        capture_output=True, text=True,
    )
    return r.stdout.strip()


def tmux_ok(*args: str) -> bool:
    r = subprocess.run(
        ["tmux", "-L", SOCKET, "-f", str(CONF), *args],
        capture_output=True, text=True,
    )
    return r.returncode == 0


def panes() -> dict[str, bool]:
    """pane_id -> alive, for every pane on the hub tmux server."""
    out = tmux("list-panes", "-a", "-F", "#{pane_id} #{pane_dead}")
    res = {}
    for line in out.splitlines():
        parts = line.split()
        if not parts:
            continue
        # pane_dead can be empty for a pane that is being created/swapped: treat as alive
        res[parts[0]] = (parts[1] if len(parts) > 1 else "0") == "0"
    return res


def right_pane() -> str:
    return tmux("display-message", "-p", "-t", f"{HUB}:main.1", "#{pane_id}")


# ---------------------------------------------------------------- store

@dataclass
class Session:
    id: str
    name: str
    llm: str  # claude | codex
    cwd: str
    created: float
    pane_id: str
    claude_uuid: str = ""
    codex_file: str = ""
    args: str = ""
    profile: str = ""
    config_dir: str = ""
    closed: float = 0.0
    role: str = ""  # "" | "admin"


def load_sessions() -> list[Session]:
    try:
        return [Session(**d) for d in json.loads(STORE.read_text())["sessions"]]
    except Exception:
        return []


def _read_store() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def _write_store(data: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    tmp.replace(STORE)


def save_sessions(items: list[Session], recent: list[str] | None = None, last_args: dict | None = None) -> None:
    data = _read_store()
    data["sessions"] = [asdict(s) for s in items]
    if recent is not None:
        data["recent"] = recent
    if last_args is not None:
        data["last_args"] = last_args
    _write_store(data)


def load_recent() -> list[str]:
    return _read_store().get("recent", [])


def load_last_args() -> dict:
    return _read_store().get("last_args", {})


def default_args(profile: str, cwd: str) -> str:
    """Remembered options: this directory's last use, else this profile's last use."""
    la = load_last_args()
    real = os.path.realpath(os.path.expanduser(cwd)) if cwd else ""
    return la.get(f"{profile}@{real}", la.get(profile, ""))


def push_recent(cwd: str) -> list[str]:
    rec = [cwd] + [c for c in load_recent() if c != cwd]
    return rec[:12]


# ---------------------------------------------------------------- hub layout

def hub_exists() -> bool:
    return tmux_ok("has-session", "-t", HUB)


def ensure_hub(restart_sidebar: bool = False) -> None:
    sidebar_cmd = shlex.join([sys.executable, "-m", "hub", "sidebar"])
    if not hub_exists():
        tmux("new-session", "-d", "-s", HUB, "-n", "main", "-x", "220", "-y", "55",
             "-c", str(PKG.parent), sidebar_cmd)
        tmux("split-window", "-h", "-t", f"{HUB}:main.0", "-c", str(PKG.parent),
             "sh -c 'echo; echo \"  n 을 눌러 새 세션을 만드세요\"; exec tail -f /dev/null'")
        tmux("resize-pane", "-t", f"{HUB}:main.0", "-x", str(SIDEBAR_WIDTH))
        tmux("select-pane", "-t", f"{HUB}:main.0")
    else:
        tmux("source-file", str(CONF))  # pick up keybinding/border changes on a running hub
        # revive sidebar if it died, or restart it to pick up new code (sessions are unaffected)
        if restart_sidebar or tmux("display-message", "-p", "-t", f"{HUB}:main.0", "#{pane_dead}") == "1":
            tmux("respawn-pane", "-k", "-t", f"{HUB}:main.0", sidebar_cmd)


def placeholder_pane() -> str:
    """Pane id of the placeholder (the right pane when nothing is shown)."""
    out = tmux("list-panes", "-a", "-F", "#{pane_id} #{session_name} #{pane_start_command}")
    for line in out.splitlines():
        if "tail -f /dev/null" in line:
            return line.split()[0]
    return ""


# ---------------------------------------------------------------- session ops

def _claude_settings() -> Path:
    hook = f"{shlex.quote(sys.executable)} {shlex.quote(str(PKG / 'hook.py'))}"

    def h(state: str):
        return [{"hooks": [{"type": "command", "command": f"{hook} {state}"}]}]

    cfg = {"hooks": {
        "SessionStart": h("idle"),
        "UserPromptSubmit": h("working"),
        "PostToolUse": h("working"),
        "Notification": h("waiting"),
        "Stop": h("idle"),
    }, "statusLine": {"type": "command", "command": f"{hook} statusline"}}
    HOME.mkdir(parents=True, exist_ok=True)
    CLAUDE_SETTINGS.write_text(json.dumps(cfg, indent=1))
    return CLAUDE_SETTINGS


# ---------------------------------------------------------------- launch profiles
# A profile = how to start an agent: binary + env (e.g. CLAUDE_CONFIG_DIR) + default flags.
# Detected from the user's shell aliases (tmux can't see aliases), plus ~/.agent-hub/profiles.json "custom".

PROFILES_FILE = HOME / "profiles.json"
_ENV_TOK = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


@dataclass
class Profile:
    name: str
    llm: str                     # claude | codex
    bin: str = ""
    env: dict | None = None
    args: str = ""

    @property
    def config_dir(self) -> str:
        e = self.env or {}
        if self.llm == "claude":
            return os.path.realpath(e.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude"))
        return os.path.realpath(e.get("CODEX_HOME") or str(Path.home() / ".codex"))


def _parse_alias(name: str, value: str) -> Profile | None:
    try:
        toks = shlex.split(value)
    except ValueError:
        return None
    env: dict = {}
    while toks and _ENV_TOK.match(toks[0]):
        k, v = toks.pop(0).split("=", 1)
        env[k] = os.path.expanduser(os.path.expandvars(v))
    if not toks or os.path.basename(toks[0]) not in ("claude", "codex"):
        return None
    return Profile(name, os.path.basename(toks[0]), toks[0], env, shlex.join(toks[1:]))


def detect_aliases() -> list[Profile]:
    """Aliases like  mycp='CLAUDE_CONFIG_DIR=~/.claude-personal claude'  -> profiles."""
    try:
        out = subprocess.run(["zsh", "-ic", "alias"], capture_output=True, text=True, timeout=20,
                             stdin=subprocess.DEVNULL).stdout
    except Exception:
        return []
    found = []
    for line in out.splitlines():
        name, eq, raw = line.partition("=")
        if not eq or name in ("claude", "codex"):
            continue
        try:
            value = " ".join(shlex.split(raw))
        except ValueError:
            continue
        pr = _parse_alias(name, value)
        if pr:
            found.append(pr)
    return found


def refresh_profiles() -> None:
    data = {}
    try:
        data = json.loads(PROFILES_FILE.read_text())
    except Exception:
        pass
    data["detected"] = {p.name: asdict(p) for p in detect_aliases()}
    HOME.mkdir(parents=True, exist_ok=True)
    PROFILES_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1))


def load_profiles() -> list[Profile]:
    res = [Profile("claude", "claude", "claude", {}), Profile("codex", "codex", "codex", {})]
    try:
        data = json.loads(PROFILES_FILE.read_text())
    except Exception:
        data = {}
    for group in ("detected", "custom"):
        for name, d in (data.get(group) or {}).items():
            try:
                pr = Profile(name, d["llm"], d.get("bin") or d["llm"], d.get("env") or {}, d.get("args", ""))
            except Exception:
                continue
            res = [r for r in res if r.name != name] + [pr]
    return res


def get_profile(name: str) -> Profile:
    for pr in load_profiles():
        if pr.name == name:
            return pr
    raise ValueError(f"알 수 없는 프로필: {name}")


def create_session(name: str, profile: str, cwd: str, args: str = "",
                   resume: str = "", codex_file: str = "", role: str = "") -> Session:
    pr = get_profile(profile)
    llm = pr.llm
    cwd = os.path.realpath(os.path.expanduser(cwd))
    if not os.path.isdir(cwd):
        raise ValueError(f"디렉터리가 없습니다: {cwd}")
    try:
        extra = shlex.split(pr.args) + shlex.split(args)
    except ValueError as e:
        raise ValueError(f"옵션 형식 오류: {e}") from e
    sid = uuid.uuid4().hex[:8]
    s = Session(id=sid, name=name or os.path.basename(cwd), llm=llm, cwd=cwd,
                created=time.time(), pane_id="", args=args.strip(),
                profile=pr.name, config_dir=pr.config_dir, role=role)
    binary = os.environ.get(f"AGENT_HUB_{llm.upper()}_BIN") or pr.bin or llm
    if llm == "claude":
        # --resume reuses the original session id, so the transcript file stays the same
        s.claude_uuid = resume or str(uuid.uuid4())
        sid_flag = ["--resume", resume] if resume else ["--session-id", s.claude_uuid]
        cmd = [binary, *sid_flag, "--settings", str(_claude_settings()), *extra]
    else:
        s.codex_file = codex_file
        cmd = [binary, *(["resume", resume] if resume else []), *extra]
    envs = [f"{k}={v}" for k, v in (pr.env or {}).items()]
    full = shlex.join(["env", f"AGENT_HUB_ID={sid}", f"AGENT_HUB_PROFILE={pr.name}", *envs, *cmd])
    fmt = "#{pane_id}"
    if tmux_ok("has-session", "-t", AGENTS):
        pid = tmux("new-window", "-d", "-P", "-F", fmt, "-t", f"{AGENTS}:", "-n", s.name, "-c", cwd, full)
    else:
        pid = tmux("new-session", "-d", "-P", "-F", fmt, "-s", AGENTS, "-n", s.name, "-c", cwd,
                   "-x", "200", "-y", "50", full)
    if not pid.startswith("%"):
        raise RuntimeError("tmux 창 생성 실패")
    s.pane_id = pid
    items = load_sessions() + [s]
    la = load_last_args()
    la[pr.name] = s.args
    la[f"{pr.name}@{cwd}"] = s.args
    save_sessions(items, push_recent(cwd), la)
    return s


def show(pane_id: str, focus: bool = True) -> None:
    """Bring a session pane into the right-hand slot of the hub."""
    cur = right_pane()
    if cur != pane_id:
        tmux("swap-pane", "-d", "-s", pane_id, "-t", f"{HUB}:main.1")
    if focus:
        tmux("select-pane", "-t", f"{HUB}:main.1")


def kill_session(s: Session) -> None:
    if right_pane() == s.pane_id:
        ph = placeholder_pane()
        if ph:
            show(ph, focus=False)
    tmux("kill-pane", "-t", s.pane_id)
    archive_session(s)
    save_sessions([x for x in load_sessions() if x.id != s.id])
    (STATUS_DIR / f"{s.id}.json").unlink(missing_ok=True)


# ---- history: only conversations that were started through the hub

HISTORY_MAX = 100


def load_history() -> list[Session]:
    out = []
    for d in _read_store().get("history", []):
        try:
            out.append(Session(**d))
        except Exception:
            continue
    return out


def archive_session(s: Session) -> None:
    """Remember a closed session so its conversation can be resumed from the sidebar."""
    if s.llm == "codex" and not s.codex_file:
        s.codex_file = _find_codex_file(s)
    s.closed = time.time()

    def same(h: Session) -> bool:
        return bool((s.claude_uuid and h.claude_uuid == s.claude_uuid) or (s.codex_file and h.codex_file == s.codex_file))

    hist = [s] + [h for h in load_history() if not same(h)]
    data = _read_store()
    data["history"] = [asdict(h) for h in hist[:HISTORY_MAX]]
    _write_store(data)


def sync_sessions() -> bool:
    """Sessions whose tmux pane is gone (hub restarted, window closed) move to history. -> changed?"""
    alive = panes()
    if not alive:  # tmux unreachable: never treat that as "everything vanished"
        return False
    items = load_sessions()
    gone = [x for x in items if x.pane_id not in alive]
    if not gone:
        return False
    for x in gone:
        archive_session(x)
        (STATUS_DIR / f"{x.id}.json").unlink(missing_ok=True)
    save_sessions([x for x in items if x.pane_id in alive])
    return True


def rename_session(sid: str, name: str) -> None:
    items = load_sessions()
    for s in items:
        if s.id == sid:
            s.name = name
    save_sessions(items)


# ---------------------------------------------------------------- status

_last: dict[str, tuple[str, float]] = {}  # pane_id -> (hash, last_change_ts)


def _track(pane_id: str) -> float:
    """Return seconds since the pane's visible output last changed."""
    out = tmux("capture-pane", "-p", "-t", pane_id)
    h = hashlib.md5(out.strip().encode()).hexdigest()
    now = time.time()
    prev = _last.get(pane_id)
    if prev is None:  # first sighting: assume it has been quiet
        _last[pane_id] = (h, now - 60)
        return 60.0
    if prev[0] != h:
        _last[pane_id] = (h, now)
        return 0.0
    return now - prev[1]


def _hook_state(sid: str) -> str | None:
    try:
        return json.loads((STATUS_DIR / f"{sid}.json").read_text())["state"]
    except Exception:
        return None


def status_of(s: Session, alive: bool) -> str:
    """working | waiting | idle | exited"""
    if not alive:
        return "exited"
    quiet = _track(s.pane_id)
    if s.llm == "claude":
        st = _hook_state(s.id)
        if st == "working" and quiet > 8:  # interrupted (Esc) -> Stop hook never fires
            return "idle"
        if st:
            return st
    return "working" if quiet < 2.5 else "idle"


# ---------------------------------------------------------------- tokens

@dataclass
class Usage:
    total: int = 0                    # tokens processed (input + output + cache writes), all models
    ctx: int = 0                      # current context size
    ctx_pct: float | None = None
    by_model: dict | None = None      # model id -> cumulative tokens
    model: str = ""                   # model used most recently


_CHUNK = 8_000_000  # bytes parsed per refresh: big transcripts catch up progressively, the UI never stalls


def _read_chunk(path: Path, off: int) -> tuple[bytes, int]:
    with open(path, "rb") as f:
        f.seek(off)
        data = f.read(_CHUNK)
    end = data.rfind(b"\n") + 1
    if end == 0 and len(data) == _CHUNK:  # one gigantic line: skip it rather than stall forever
        end = len(data)
    return data[:end], end


_cl: dict[str, dict] = {}


def _claude_usage(s: Session) -> Usage:
    enc = re.sub(r"[^A-Za-z0-9]", "-", s.cwd)
    p = Path(s.config_dir or Path.home() / ".claude") / "projects" / enc / f"{s.claude_uuid}.jsonl"
    if not p.exists():
        return Usage()
    st = _cl.setdefault(str(p), {"off": 0, "msgs": {}, "ctx": 0, "model": ""})
    if p.stat().st_size < st["off"]:  # rewritten/truncated -> start over
        st.update(off=0, msgs={}, ctx=0, model="")
    data, end = _read_chunk(p, st["off"])
    for line in data.splitlines():
        if b'"usage"' not in line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        m = d.get("message")
        if d.get("type") != "assistant" or not isinstance(m, dict) or not m.get("usage"):
            continue
        model = m.get("model") or ""
        if model.startswith("<"):  # <synthetic> (errors etc.) carries no real usage
            continue
        u = m["usage"]
        # one API message can span several lines with the same id: keep the latest
        st["msgs"][m.get("id") or d.get("uuid")] = (
            model, u.get("input_tokens", 0) + u.get("output_tokens", 0) + u.get("cache_creation_input_tokens", 0))
        st["ctx"] = (u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                     + u.get("cache_creation_input_tokens", 0))
        st["model"] = model
    st["off"] += end
    by: dict[str, int] = {}
    for model, n in st["msgs"].values():
        by[model or "?"] = by.get(model or "?", 0) + n
    return Usage(total=sum(by.values()), ctx=st["ctx"], by_model=by, model=st["model"])


def _find_codex_file(s: Session) -> str:
    root = Path.home() / ".codex" / "sessions"
    if not root.exists():
        return ""
    claimed = {x.codex_file for x in load_sessions() if x.codex_file}
    start = time.localtime(s.created - 86400)
    cands = []
    for p in root.glob("*/*/*/rollout-*.jsonl"):
        try:
            if p.stat().st_mtime < s.created - 5 or str(p) in claimed:
                continue
            with open(p) as f:
                meta = json.loads(f.readline())
            if meta.get("payload", {}).get("cwd") == s.cwd:
                cands.append((p.stat().st_ctime, str(p)))
        except Exception:
            continue
    del start
    return min(cands)[1] if cands else ""


_cx: dict[str, dict] = {}


def _codex_usage(s: Session) -> Usage:
    if not s.codex_file:
        found = _find_codex_file(s)
        if not found:
            return Usage()
        items = load_sessions()
        for x in items:
            if x.id == s.id:
                x.codex_file = found
        save_sessions(items)
        s.codex_file = found
    p = Path(s.codex_file)
    if not p.exists():
        return Usage()
    st = _cx.setdefault(s.codex_file, {"off": 0, "prev": 0, "model": "", "by": {}, "ctx": 0, "pct": None})
    if p.stat().st_size < st["off"]:
        st.update(off=0, prev=0, model="", by={}, ctx=0, pct=None)
    data, end = _read_chunk(p, st["off"])
    for line in data.splitlines():
        try:
            if b'"turn_context"' in line:
                d = json.loads(line)
                if d.get("type") == "turn_context":
                    st["model"] = (d.get("payload") or {}).get("model") or st["model"]
            elif b'"token_count"' in line:
                pl = json.loads(line).get("payload") or {}
                info = pl.get("info") if pl.get("type") == "token_count" else None
                if not info:
                    continue
                total = info["total_token_usage"]["total_tokens"]
                if total > st["prev"]:  # cumulative counter: attribute the increase to the model in use
                    key = st["model"] or "?"
                    st["by"][key] = st["by"].get(key, 0) + total - st["prev"]
                    st["prev"] = total
                last = info["last_token_usage"]["input_tokens"]
                win = info.get("model_context_window") or 0
                st["ctx"], st["pct"] = last, (100 * last / win) if win else None
        except Exception:
            continue
    st["off"] += end
    return Usage(total=st["prev"], ctx=st["ctx"], ctx_pct=st["pct"], by_model=dict(st["by"]), model=st["model"])


def usage_of(s: Session) -> Usage:
    try:
        return _claude_usage(s) if s.llm == "claude" else _codex_usage(s)
    except Exception:
        return Usage()


def fmt_tok(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1000:
        return f"{n / 1000:.1f}k"
    return str(n)


# ---------------------------------------------------------------- models / options

CLAUDE_MODELS = [
    ("Fable 5.2", "claude-fable-5-2"),
    ("Opus 5.5", "claude-opus-5-5"),
    ("Sonnet 5.5", "claude-sonnet-5-5"),
    ("Haiku 5.5", "claude-haiku-5-5"),
]


def model_presets(llm: str) -> list[tuple[str, str]]:
    """[(label, model-id)] selectable in the new-session dialog."""
    if llm == "claude":
        return CLAUDE_MODELS
    try:  # codex keeps the list of models it offers in its own cache
        ms = json.loads((Path.home() / ".codex" / "models_cache.json").read_text())["models"]
        return [(m.get("display_name") or m["slug"], m["slug"]) for m in ms if m.get("visibility") == "list"]
    except Exception:
        return []


def parse_args(args: str) -> tuple[bool, str, str]:
    """-> (chrome, model, remaining args). Understands --model X / --model=X / -m X."""
    try:
        toks = shlex.split(args)
    except ValueError:
        return False, "", args
    chrome, model, rest, i = False, "", [], 0
    while i < len(toks):
        t = toks[i]
        if t == "--chrome":
            chrome = True
        elif t in ("--model", "-m") and i + 1 < len(toks):
            model = toks[i + 1]
            i += 1
        elif t.startswith("--model="):
            model = t.split("=", 1)[1]
        else:
            rest.append(t)
        i += 1
    return chrome, model, shlex.join(rest)


def join_args(llm: str, chrome: bool, model: str, rest: str) -> str:
    parts = []
    if chrome and llm == "claude":
        parts.append("--chrome")
    if model:
        parts += ["--model" if llm == "claude" else "-m", shlex.quote(model)]
    if rest.strip():
        parts.append(rest.strip())
    return " ".join(parts)


# ---------------------------------------------------------------- past conversations (resume)

@dataclass
class Past:
    llm: str
    sid: str
    cwd: str
    mtime: float
    prompt: str
    file: str
    profile: str = ""


_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _first_text(content) -> str:
    if isinstance(content, list):
        content = " ".join(b.get("text", "") for b in content if isinstance(b, dict))
    if isinstance(content, str):
        c = content.strip()
        if c and not c.startswith("<"):
            return " ".join(c.split())
    return ""


def _parse_claude_past(p: Path) -> Past | None:
    cwd = prompt = ""
    try:
        with open(p, encoding="utf-8", errors="ignore") as f:
            for i, line in enumerate(f):
                if i > 300 or (cwd and prompt):
                    break
                if '"user"' not in line and not (not cwd and '"cwd"' in line):
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                cwd = cwd or d.get("cwd", "")
                if not prompt and d.get("type") == "user" and not d.get("isMeta"):
                    m = d.get("message")
                    prompt = _first_text(m.get("content") if isinstance(m, dict) else None)
    except Exception:
        return None
    if not cwd:
        return None
    return Past("claude", p.stem, cwd, p.stat().st_mtime, prompt, str(p))


def _parse_codex_past(p: Path) -> Past | None:
    sid = cwd = prompt = ""
    try:
        with open(p, encoding="utf-8", errors="ignore") as f:
            for i, line in enumerate(f):
                if i > 300 or (sid and prompt):
                    break
                if '"session_meta"' not in line and '"user_message"' not in line:
                    continue  # cheap prefilter: most lines are huge and irrelevant
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                pl = d.get("payload") or {}
                if d.get("type") == "session_meta":
                    sid, cwd = pl.get("id", ""), pl.get("cwd", "")
                elif not prompt and d.get("type") == "event_msg" and pl.get("type") == "user_message":
                    prompt = _first_text(pl.get("message"))
    except Exception:
        return None
    if not (sid and cwd):
        return None
    return Past("codex", sid, cwd, p.stat().st_mtime, prompt, str(p))


_hist_cache: dict[tuple[str, float], Past | None] = {}


def _parse_cached(f: Path, fn) -> Past | None:
    key = (str(f), f.stat().st_mtime)
    if key not in _hist_cache:
        _hist_cache[key] = fn(f)
    r = _hist_cache[key]
    return Past(**asdict(r)) if r else None


def list_history() -> list[Past]:
    """Conversations started through the hub that are no longer running, newest first."""
    mine = load_sessions()
    used_c = {x.claude_uuid for x in mine if x.claude_uuid}
    used_x = {x.codex_file for x in mine if x.codex_file}
    out: list[Past] = []
    for h in load_history():
        try:
            if h.llm == "claude":
                enc = re.sub(r"[^A-Za-z0-9]", "-", h.cwd)
                f, fn = Path(h.config_dir or Path.home() / ".claude") / "projects" / enc / f"{h.claude_uuid}.jsonl", _parse_claude_past
            else:
                f, fn = Path(h.codex_file or "/nonexistent"), _parse_codex_past
            if not f.exists():  # the conversation never got a message -> nothing to resume
                continue
            r = _parse_cached(f, fn)
        except Exception:
            continue
        if not r or not r.prompt or r.sid in used_c or r.file in used_x:
            continue
        r.profile = h.profile or h.llm
        out.append(r)
    out.sort(key=lambda r: r.mtime, reverse=True)
    return out


# ---------------------------------------------------------------- plan usage (rate limits) per profile

@dataclass
class Limit:
    name: str                  # profile name
    llm: str
    windows: list              # [(label, used_pct | None, resets_at | None)]
    ts: float = 0.0            # when the numbers were last observed


def _win_label(minutes: int | None) -> str:
    if not minutes:
        return "?"
    return f"{minutes // 1440}d" if minutes % 1440 == 0 else f"{minutes // 60}h"


def _recent_rollouts(root: Path, n: int = 5) -> list[Path]:
    """Newest codex rollout files, walking the date folders newest-first (avoids globbing everything)."""
    found: list[Path] = []
    try:
        for y in sorted(os.listdir(root), reverse=True):
            for m in sorted(os.listdir(root / y), reverse=True):
                for d in sorted(os.listdir(root / y / m), reverse=True):
                    found += sorted((root / y / m / d).glob("rollout-*.jsonl"),
                                    key=lambda p: p.stat().st_mtime, reverse=True)
                    if len(found) >= n:
                        return found[:n]
    except Exception:
        pass
    return found[:n]


def _codex_limit(pr: Profile) -> Limit:
    for f in _recent_rollouts(Path(pr.config_dir) / "sessions"):
        try:
            with open(f, "rb") as fh:
                fh.seek(0, 2)
                fh.seek(max(0, fh.tell() - 400_000))
                tail = fh.read().decode("utf-8", "ignore")
        except Exception:
            continue
        for line in reversed(tail.splitlines()):
            if '"rate_limits"' not in line or '"token_count"' not in line:
                continue
            try:
                d = json.loads(line)
                rl = d["payload"]["rate_limits"]
                wins = [(_win_label(w.get("window_minutes")), w.get("used_percent"), w.get("resets_at"))
                        for w in (rl.get("primary"), rl.get("secondary")) if isinstance(w, dict)]
                ts = f.stat().st_mtime
                return Limit(pr.name, "codex", wins, ts)
            except Exception:
                continue
    return Limit(pr.name, "codex", [])


def _claude_limit(pr: Profile) -> Limit:
    try:
        d = json.loads((HOME / "usage" / f"{pr.name}.json").read_text())
        w = d.get("windows", {})
        wins = [(lab, (w.get(k) or {}).get("pct"), (w.get(k) or {}).get("resets_at"))
                for lab, k in (("5h", "five_hour"), ("7d", "seven_day")) if k in w]
        return Limit(pr.name, "claude", wins, d.get("ts", 0.0))
    except Exception:
        return Limit(pr.name, "claude", [])


def usage_limits() -> list[Limit]:
    out, seen = [], set()
    for pr in load_profiles():
        if pr.config_dir in seen:  # aliases sharing a config dir share the same account
            continue
        seen.add(pr.config_dir)
        out.append(_claude_limit(pr) if pr.llm == "claude" else _codex_limit(pr))
    return out


# ---------------------------------------------------------------- admin agent
# A pinned session whose LLM drives the hub through the `agent-hub` CLI (list/send/tail/spawn/close/...).

CONFIG_FILE = HOME / "config.json"
ADMIN_DIR = HOME / "admin"
ADMIN_NAME = "어드민"
HUB_BIN = str(PKG.parent / "bin" / "agent-hub")


def load_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text())
    except Exception:
        return {}


def admin_profile() -> str:
    name = load_config().get("admin_profile", "claude")
    return name if any(p.name == name for p in load_profiles()) else "claude"


def set_admin_profile(name: str) -> None:
    get_profile(name)  # validates
    cfg = load_config()
    cfg["admin_profile"] = name
    HOME.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=1))


ADMIN_GUIDE = f"""\
# Agent Hub 어드민

당신은 Agent Hub(tmux 기반 Claude/Codex 세션 관리 허브)의 **어드민 에이전트**입니다.
사용자의 자연어 지시를 받아 아래 CLI로 다른 세션을 관리합니다. 항상 한국어로, 짧게 답하세요.

CLI: `{HUB_BIN}`

| 명령 | 설명 |
|---|---|
| `list` | 모든 세션: id, 이름, 프로필, 상태(working/waiting/idle/exited), 경로, 토큰 |
| `tail <세션> [줄수=40]` | 세션 화면의 최근 출력 읽기 |
| `send <세션> <텍스트>` | 세션에 프롬프트를 입력하고 Enter (세션 = id, 이름 또는 id 앞부분) |
| `spawn [--profile P] [--name N] [--cwd DIR] [-- 추가옵션]` | 새 세션 생성 (프로필: `profiles` 로 확인) |
| `profiles` | 사용 가능한 프로필 |
| `rename <세션> <새이름>` | 이름 변경 |
| `close <세션>` | 세션 닫기 (대화 기록은 '지난 대화'에 남음) |
| `history [시간=6]` | 세션별 활동 타임라인(작업/입력대기/유휴 막대). 병목·놀고 있는 세션 파악용 |
| `show <세션>` | 오른쪽 화면에 해당 세션을 띄움 |

## 원칙
- 지시가 모호하면 `list` 로 현황부터 보고, 필요하면 한 번만 되물으세요.
- `working` 상태인 세션에 `send` 하거나 `close` 하기 전에는 사용자에게 확인받으세요.
- 세션을 `close` 하거나 여러 세션에 일괄 `send` 하기 전에는 대상을 먼저 보여주고 확인받으세요.
- `send` 후에는 잠시 뒤 `tail` 로 결과를 확인해 요약해 주세요.
- 허브 밖의 파일이나 시스템은 건드리지 말고, 이 CLI 만 사용하세요. 어드민 자신은 close/send 대상이 아닙니다.
"""


def _write_admin_files() -> None:
    ADMIN_DIR.mkdir(parents=True, exist_ok=True)
    (ADMIN_DIR / "CLAUDE.md").write_text(ADMIN_GUIDE)
    (ADMIN_DIR / "AGENTS.md").write_text(ADMIN_GUIDE)
    cdir = ADMIN_DIR / ".claude"
    cdir.mkdir(exist_ok=True)
    (cdir / "settings.json").write_text(json.dumps(
        {"permissions": {"allow": [f"Bash({HUB_BIN} *)"]}}, indent=1))


def find_admin() -> Session | None:
    alive = panes()
    return next((s for s in load_sessions() if s.role == "admin" and s.pane_id in alive), None)


def ensure_admin() -> Session:
    s = find_admin()
    if s:
        return s
    _write_admin_files()
    return create_session(ADMIN_NAME, admin_profile(), str(ADMIN_DIR), role="admin")


# ---- tools used by the admin CLI

def find_session(ref: str) -> Session:
    items = load_sessions()
    hit = [s for s in items if ref in (s.id, s.name)] or [s for s in items if s.id.startswith(ref)]
    if len(hit) != 1:
        raise ValueError(f"세션을 특정할 수 없습니다: {ref!r} ({len(hit)}개 일치)")
    return hit[0]


def send_text(s: Session, text: str) -> None:
    if s.role == "admin":
        raise ValueError("어드민 자신에게는 보낼 수 없습니다")
    if not panes().get(s.pane_id, False):
        raise ValueError("종료된 세션입니다")
    tmux("send-keys", "-t", s.pane_id, "-l", text)
    time.sleep(0.4)  # let the TUI ingest the text before Enter
    tmux("send-keys", "-t", s.pane_id, "Enter")


def tail_text(s: Session, lines: int = 40) -> str:
    out = tmux("capture-pane", "-p", "-J", "-t", s.pane_id, "-S", f"-{max(lines, 1) + 200}")
    return "\n".join([ln.rstrip() for ln in out.rstrip().splitlines()][-lines:])


# ---------------------------------------------------------------- activity timeline
# Every state change of every session is appended to timeline.jsonl; the timeline view buckets it.

TIMELINE = HOME / "timeline.jsonl"
TIMELINE_KEEP = 48 * 3600
_tl_last: dict[str, str] | None = None


def _tl_events() -> list[dict]:
    out = []
    try:
        for ln in TIMELINE.read_text().splitlines():
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
    except OSError:
        pass
    return out


def _tl_init() -> dict[str, str]:
    global _tl_last
    if _tl_last is None:
        ev = _tl_events()
        cutoff = time.time() - TIMELINE_KEEP
        if len(ev) > 5000:  # prune old history; keep each session's last state as an anchor
            last = {e["id"]: e for e in ev}
            keep = [e for e in ev if e["t"] >= cutoff] + [e for e in last.values() if e["t"] < cutoff]
            keep.sort(key=lambda e: e["t"])
            TIMELINE.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in keep))
            ev = keep
        _tl_last = {}
        for e in ev:
            _tl_last[e["id"]] = e["state"]
    return _tl_last


def record_states(cur: list[tuple[str, str, str]]) -> None:
    """cur = [(session id, name, state)]. Appends only the changes ("gone" when a session vanished)."""
    last = _tl_init()
    now = time.time()
    lines = []
    seen = set()
    for sid, name, state in cur:
        seen.add(sid)
        if last.get(sid) != state:
            last[sid] = state
            lines.append({"t": now, "id": sid, "name": name, "state": state})
    for sid in [k for k, v in last.items() if k not in seen and v != "gone"]:
        last[sid] = "gone"
        lines.append({"t": now, "id": sid, "name": "", "state": "gone"})
    if lines:
        HOME.mkdir(parents=True, exist_ok=True)
        with TIMELINE.open("a") as f:
            f.write("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in lines))


_TL_PRIO = ("waiting", "working", "idle", "exited")


def timeline(hours: float, buckets: int) -> tuple[float, float, list[dict]]:
    """-> (t0, step seconds, rows) ; each row: name, cells[state|None], secs{state: seconds}."""
    now = time.time()
    t0 = now - hours * 3600
    step = hours * 3600 / buckets
    by: dict[str, list[dict]] = {}
    for e in _tl_events():
        by.setdefault(e["id"], []).append(e)
    rows = []
    for sid, evs in by.items():
        evs.sort(key=lambda e: e["t"])
        name = next((e["name"] for e in reversed(evs) if e["name"]), sid)
        segs = []  # (start, end, state) clipped to the window
        for i, e in enumerate(evs):
            a = e["t"]
            b = evs[i + 1]["t"] if i + 1 < len(evs) else now
            if e["state"] == "gone" or b <= t0:
                continue
            segs.append((max(a, t0), b, e["state"]))
        if not segs:
            continue
        cells: list[str | None] = []
        for k in range(buckets):
            lo, hi = t0 + k * step, t0 + (k + 1) * step
            dur: dict[str, float] = {}
            for a, b, st in segs:
                ov = min(b, hi) - max(a, lo)
                if ov > 0:
                    dur[st] = dur.get(st, 0) + ov
            if not dur:
                cells.append(None)
            else:  # a short wait still matters: waiting wins when it covers >=20% of the bucket
                cells.append("waiting" if dur.get("waiting", 0) >= step * 0.2 else max(dur, key=lambda x: dur[x]))
        secs: dict[str, float] = {}
        for a, b, st in segs:
            secs[st] = secs.get(st, 0) + (b - a)
        rows.append({"id": sid, "name": name, "cells": cells, "secs": secs, "first": segs[0][0]})
    rows.sort(key=lambda r: r["first"])
    return t0, step, rows


def fmt_dur(sec: float) -> str:
    m = int(sec // 60)
    return f"{m // 60}h{m % 60:02d}m" if m >= 60 else f"{m}m"


def popup_timeline() -> None:
    """Open the timeline popup over the hub client (non-blocking)."""
    subprocess.Popen(["tmux", "-L", SOCKET, "display-popup", "-E", "-w", "92%", "-h", "85%",
                      "-d", str(PKG.parent), "-t", f"{HUB}:main.0",
                      shlex.join([sys.executable, "-m", "hub", "timeline"])],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def popup_overview() -> None:
    """Open the all-sessions overview popup over the hub client (non-blocking)."""
    subprocess.Popen(["tmux", "-L", SOCKET, "display-popup", "-E", "-w", "92%", "-h", "85%",
                      "-d", str(PKG.parent), "-t", f"{HUB}:main.0",
                      shlex.join([sys.executable, "-m", "hub", "overview"])],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def popup_live() -> None:
    """Full-screen ambient live feed popup (non-blocking)."""
    subprocess.Popen(["tmux", "-L", SOCKET, "display-popup", "-E", "-w", "100%", "-h", "100%",
                      "-d", str(PKG.parent), "-t", f"{HUB}:main.0",
                      shlex.join([sys.executable, "-m", "hub", "live"])],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def popup_usage() -> None:
    """Usage history dashboard popup (non-blocking)."""
    subprocess.Popen(["tmux", "-L", SOCKET, "display-popup", "-E", "-w", "92%", "-h", "90%",
                      "-d", str(PKG.parent), "-t", f"{HUB}:main.0",
                      shlex.join([sys.executable, "-m", "hub", "usage"])],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
