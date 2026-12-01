"""Usage history: aggregate token use per day/hour/model/project from the Claude & Codex transcripts."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path

from . import core, prices

CACHE = core.HOME / "usage-history.json"
DAYS = 14
VERSION = 2
# per (day, hour, model): [tokens shown, input, output, cache write 5m, cache write 1h, cache read]
ZERO = [0, 0, 0, 0, 0, 0]


def _local(ts: str) -> tuple[str, int] | None:
    try:
        d = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()
        return d.strftime("%Y-%m-%d"), d.hour
    except Exception:  # noqa: BLE001
        return None


def _add(acc: dict, day: str, hour: int, model: str, vec: list[int]) -> None:
    cur = acc.setdefault(f"{day}|{hour:02d}", {}).setdefault(model, list(ZERO))
    for i, v in enumerate(vec):
        cur[i] += v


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
            inp, out = u.get("input_tokens", 0), u.get("output_tokens", 0)
            cw = u.get("cache_creation_input_tokens", 0)
            cc = u.get("cache_creation") or {}
            cw1h = cc.get("ephemeral_1h_input_tokens", 0)
            cw5 = cc.get("ephemeral_5m_input_tokens", cw - cw1h)  # no breakdown -> all 5-minute writes
            vec = [inp + out + cw, inp, out, cw5, cw1h, u.get("cache_read_input_tokens", 0)]
            # one API message can span several lines with the same id: keep the latest
            msgs[m.get("id") or d.get("uuid") or str(len(msgs))] = (d.get("timestamp", ""), model or "?", vec)
    acc: dict = {}
    for ts, model, vec in msgs.values():
        t = _local(ts)
        if t and any(vec):
            _add(acc, t[0], t[1], model, vec)
    return {"acc": acc, "proj": proj or p.parent.name[-20:]}


def _scan_codex(p: Path) -> dict:
    model, prev, proj = "?", {}, ""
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
                    tot = info["total_token_usage"]
                    if tot.get("total_tokens", 0) > prev.get("total_tokens", 0):  # cumulative counters
                        dl = {k: max(0, tot.get(k, 0) - prev.get(k, 0))
                              for k in ("total_tokens", "input_tokens", "cached_input_tokens", "output_tokens")}
                        t = _local(d.get("timestamp", ""))
                        if t:  # codex input_tokens includes the cached part
                            _add(acc, t[0], t[1], model,
                                 [dl["total_tokens"], max(0, dl["input_tokens"] - dl["cached_input_tokens"]),
                                  dl["output_tokens"], 0, 0, dl["cached_input_tokens"]])
                        prev = dict(tot)
            except Exception:  # noqa: BLE001
                continue
    return {"acc": acc, "proj": proj or "codex"}


def _roots(llm: str) -> set[Path]:
    """Config dirs to scan: the default one plus every profile's and every known session's."""
    var, default = ("CLAUDE_CONFIG_DIR", ".claude") if llm == "claude" else ("CODEX_HOME", ".codex")
    dirs = {Path.home() / default}
    try:
        for s in core.load_sessions() + core.load_history():
            if s.llm == llm and s.config_dir:
                dirs.add(Path(s.config_dir))
        for pr in core.load_profiles():
            v = (pr.env or {}).get(var)
            if pr.llm == llm and v:
                dirs.add(Path(v).expanduser())
    except Exception:  # noqa: BLE001
        pass
    return {Path(os.path.realpath(d)) for d in dirs}


def collect() -> dict:
    """Scan the transcripts (cached per file) and aggregate; see aggregate() for the result shape."""
    try:
        cache = json.loads(CACHE.read_text())
        if cache.get("v") != VERSION:
            cache = {"v": VERSION, "files": {}}
    except Exception:  # noqa: BLE001
        cache = {"v": VERSION, "files": {}}
    files: dict = cache["files"]
    cutoff = time.time() - DAYS * 86400
    cands: list[tuple[Path, str]] = []
    for root in _roots("claude"):
        cands += [(p, "claude") for p in (root / "projects").rglob("*.jsonl")]
    for root in _roots("codex"):
        cands += [(p, "codex") for p in (root / "sessions").rglob("rollout-*.jsonl")]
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

    return aggregate(files.values(), prices.load())


def aggregate(files, table: dict) -> dict:
    """Fold per-file counts of the last DAYS days into what the dashboard shows.
    Cost is None for models without a known price."""
    days: dict[str, dict[str, int]] = {}
    cost_days: dict[str, float] = {}
    cost_model: dict[str, float | None] = {}
    hours = [0] * 24
    proj: dict[str, int] = {}
    today = time.strftime("%Y-%m-%d")
    week = time.strftime("%Y-%m-%d", time.localtime(time.time() - 6 * 86400))
    first = time.strftime("%Y-%m-%d", time.localtime(time.time() - (DAYS - 1) * 86400))
    for c in files:
        for k, by in c["acc"].items():
            day, hh = k.split("|")
            if day < first:  # a long-lived conversation also holds older use: keep every figure on one period
                continue
            for model, vec in by.items():
                n = vec[0]
                days.setdefault(day, {})
                days[day][model] = days[day].get(model, 0) + n
                usd = prices.cost(model, *vec[1:], table)
                if usd is None:
                    cost_model.setdefault(model, None)
                else:
                    cost_days[day] = cost_days.get(day, 0.0) + usd
                    cost_model[model] = (cost_model.get(model) or 0.0) + usd
                if day == today:
                    hours[int(hh)] += n
                if day >= week:
                    proj[c["proj"]] = proj.get(c["proj"], 0) + n
    return {"days": days, "cost_days": cost_days, "cost_model": cost_model, "hours": hours, "proj": proj,
            "files": len(files)}
