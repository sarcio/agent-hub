"""Claude Code hook for the hub.

  hook.py <working|waiting|idle>   record the session state for the sidebar
  hook.py statusline               receive Claude's status-line JSON on stdin, store plan
                                   rate limits per profile, then run the user's own status
                                   line (if any) so it keeps working inside hub sessions.

Identity comes from $AGENT_HUB_ID / $AGENT_HUB_PROFILE, set by the hub when it launches Claude.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HOME = Path(os.environ.get("AGENT_HUB_HOME", Path.home() / ".agent-hub"))


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def user_statusline(d: dict) -> str | None:
    """The status line the user would have had without the hub (project > user settings)."""
    cwd = (d.get("workspace") or {}).get("current_dir") or d.get("cwd") or os.getcwd()
    cfg = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    for f in (Path(cwd) / ".claude" / "settings.local.json", Path(cwd) / ".claude" / "settings.json",
              cfg / "settings.json"):
        try:
            sl = json.loads(f.read_text()).get("statusLine")
        except Exception:
            continue
        if isinstance(sl, dict) and sl.get("type") == "command" and sl.get("command"):
            return sl["command"]
    return None


def statusline() -> None:
    raw = sys.stdin.read()
    try:
        d = json.loads(raw)
    except Exception:
        d = {}
    prof = os.environ.get("AGENT_HUB_PROFILE")
    rl = d.get("rate_limits") or {}
    if prof and isinstance(rl, dict):
        wins = {k: {"pct": v.get("used_percentage"), "resets_at": v.get("resets_at")}
                for k, v in rl.items() if k in ("five_hour", "seven_day") and isinstance(v, dict)}
        if wins:
            write_json(HOME / "usage" / f"{prof}.json", {"ts": time.time(), "windows": wins})
    cmd = user_statusline(d)
    if cmd:
        try:
            r = subprocess.run(cmd, shell=True, input=raw, capture_output=True, text=True, timeout=5)
            sys.stdout.write(r.stdout)
        except Exception:
            pass


def main() -> None:
    if len(sys.argv) < 2:
        return
    if sys.argv[1] == "statusline":
        statusline()
        return
    sid = os.environ.get("AGENT_HUB_ID")
    if sid:
        write_json(HOME / "status" / f"{sid}.json", {"state": sys.argv[1], "ts": time.time()})


main()
