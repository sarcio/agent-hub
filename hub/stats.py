"""Usage history: aggregate token use per day/hour/model/project from the Claude & Codex transcripts."""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from . import core

CACHE = core.HOME / "usage-history.json"
DAYS = 14
VERSION = 1


def _local(ts: str) -> tuple[str, int] | None:
    try:
        d = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()
        return d.strftime("%Y-%m-%d"), d.hour
    except Exception:  # noqa: BLE001
        return None


def _add(acc: dict, day: str, hour: int, model: str, n: int) -> None:
    k = f"{day}|{hour:02d}"
    acc.setdefault(k, {})
    acc[k][model] = acc[k].get(model, 0) + n


def _scan_claude(p: Path) -> dict:
    msgs: dict[str, tuple] = {}
    proj = ""
    with open(p, "rb") as f:
        for line in f:
            if b'"usage"' not in line:
                continue
            try:
                d = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            m = d.get("message")
            if d.get("type") != "assistant" or not isinstance(m, dict) or not m.get("usage"):
                continue
            model = m.get("model") or ""
            if model.startswith("<"):
                continue
            proj = proj or Path(d.get("cwd") or "").name
            u = m["usage"]
            n = u.get("input_tokens", 0) + u.get("output_tokens", 0) + u.get("cache_creation_input_tokens", 0)
            msgs[m.get("id") or d.get("uuid") or str(len(msgs))] = (d.get("timestamp", ""), model or "?", n)
    acc: dict = {}
    for ts, model, n in msgs.values():
        t = _local(ts)
        if t and n:
            _add(acc, t[0], t[1], model, n)
    return {"acc": acc, "proj": proj or p.parent.name[-20:]}


def _scan_codex(p: Path) -> dict:
    model, prev, proj = "?", 0, ""
    acc: dict = {}
    with open(p, "rb") as f:
        for line in f:
            try:
                if b'"turn_context"' in line or b'"session_meta"' in line:
                    d = json.loads(line)
                    pl = d.get("payload") or {}
                    model = pl.get("model") or model
                    proj = proj or Path(pl.get("cwd") or "").name
                elif b'"token_count"' in line:
                    d = json.loads(line)
                    pl = d.get("payload") or {}
                    info = pl.get("info") if pl.get("type") == "token_count" else None
                    if not info:
                        continue
                    total = info["total_token_usage"]["total_tokens"]
                    if total > prev:
                        t = _local(d.get("timestamp", ""))
                        if t:
                            _add(acc, t[0], t[1], model, total - prev)
                        prev = total
            except Exception:  # noqa: BLE001
                continue
    return {"acc": acc, "proj": proj or "codex"}


def _roots() -> list[Path]:
    dirs = {Path.home() / ".claude"}
    try:
        for s in core.load_sessions() + core.load_history():
            if s.config_dir:
                dirs.add(Path(s.config_dir))
        for pr in core.load_profiles():
            v = (pr.env or {}).get("CLAUDE_CONFIG_DIR")
            if v:
                dirs.add(Path(v).expanduser())
    except Exception:  # noqa: BLE001
        pass
    return [d / "projects" for d in dirs]


def collect() -> dict:
    """-> {"days": {date: {model: n}}, "hours": {hh: n} (today), "proj": {name: n} (7d), "files": n}"""
    try:
        cache = json.loads(CACHE.read_text())
        if cache.get("v") != VERSION:
            cache = {"v": VERSION, "files": {}}
    except Exception:  # noqa: BLE001
        cache = {"v": VERSION, "files": {}}
    files: dict = cache["files"]
    cutoff = time.time() - DAYS * 86400
    cands: list[tuple[Path, str]] = []
    for root in _roots():
        if root.exists():
            cands += [(p, "claude") for p in root.rglob("*.jsonl")]
    cx = Path.home() / ".codex" / "sessions"
    if cx.exists():
        cands += [(p, "codex") for p in cx.rglob("rollout-*.jsonl")]
    live = set()
    for p, kind in cands:
        try:
            st = p.stat()
        except OSError:
            continue
        if st.st_mtime < cutoff:
            continue
        key = str(p)
        live.add(key)
        c = files.get(key)
        if c and c["size"] == st.st_size and c["mtime"] == st.st_mtime:
            continue
        try:
            r = _scan_claude(p) if kind == "claude" else _scan_codex(p)
        except OSError:
            continue
        files[key] = {"size": st.st_size, "mtime": st.st_mtime, **r}
    for k in [k for k in files if k not in live]:
        del files[k]
    try:
        CACHE.write_text(json.dumps(cache))
    except OSError:
        pass

    days: dict[str, dict[str, int]] = {}
    hours = [0] * 24
    proj: dict[str, int] = {}
    today = time.strftime("%Y-%m-%d")
    week = time.strftime("%Y-%m-%d", time.localtime(time.time() - 6 * 86400))
    for c in files.values():
        for k, by in c["acc"].items():
            day, hh = k.split("|")
            for model, n in by.items():
                days.setdefault(day, {})
                days[day][model] = days[day].get(model, 0) + n
                if day == today:
                    hours[int(hh)] += n
                if day >= week:
                    proj[c["proj"]] = proj.get(c["proj"], 0) + n
    return {"days": days, "hours": hours, "proj": proj, "files": len(files)}
