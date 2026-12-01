"""Render the README screenshots (docs/*.svg) from made-up demo data.

    PYTHONPATH=. .venv/bin/python scripts/screenshots.py

Nothing here reads real sessions, transcripts or usage: every data source is replaced with the
fixtures below, and the data dir points at a throwaway folder.
"""
from __future__ import annotations

import asyncio
import os
import random
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

os.environ["AGENT_HUB_HOME"] = tempfile.mkdtemp(prefix="agent-hub-shots-")
os.environ["AGENT_HUB_SOCKET"] = "agenthub-shots"

from hub import core, stats  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "docs"
HOME = os.path.expanduser("~")
NOW = time.time()
rnd = random.Random(7)

DEMO = [  # name, llm, dir, state, minutes old, tokens, ctx %, model, latest output
    ("admin", "claude", "~/.agent-hub/admin", "idle", 190, 48_200, 6, "claude-sonnet-5-5",
     ["세션 3개가 작업 중이고 1개가 입력을 기다립니다."]),
    ("checkout-api", "claude", "~/work/shop/checkout-api", "waiting", 74, 1_820_000, 41, "claude-opus-5-5",
     ["Run the database migration on staging?", "❯ 1. Yes   2. No, keep editing"]),
    ("web-ui", "claude", "~/work/shop/web-ui", "working", 52, 960_400, 33, "claude-sonnet-5-5",
     ["Edit src/components/CartSummary.tsx", "✓ 14 tests passed (2.1s)"]),
    ("search-index", "codex", "~/work/shop/search-index", "working", 31, 402_000, 22, "gpt-demo",
     ["Reindexing 48,210 documents…", "batch 37/120 written"]),
    ("docs-site", "claude", "~/work/docs-site", "working", 12, 88_300, 9, "claude-haiku-5-5",
     ["Read guides/quickstart.md", "Rewriting the install section"]),
    ("load-test", "claude", "~/work/shop/load-test", "idle", 240, 310_900, 18, "claude-sonnet-5-5",
     ["Report written to reports/p95-latency.md"]),
]
SESSIONS = [core.Session(id=f"s{i}", name=n, llm=llm, cwd=d.replace("~", HOME), created=NOW - m * 60,
                         pane_id=f"%{i}", profile=llm, role="admin" if n == "admin" else "")
            for i, (n, llm, d, _, m, *_r) in enumerate(DEMO)]
STATE = {s.id: row[3] for s, row in zip(SESSIONS, DEMO)}
ROW = {s.id: row for s, row in zip(SESSIONS, DEMO)}
_calls = {"n": 0}


def tail_text(s, lines=40):
    row = ROW[s.id]
    if row[3] != "working":
        return "\n".join(row[8])
    _calls["n"] += 1  # working sessions print something new on every sample
    return "\n".join(row[8] + [f"step {_calls['n']}: {rnd.choice(['compile', 'lint', 'test', 'write', 'read'])} ok"
                               for _ in range(rnd.randint(0, 3))])


def usage_of(s):
    row = ROW[s.id]
    return core.Usage(total=row[5], ctx=row[6] * 10_000, ctx_pct=float(row[6]), by_model={row[7]: row[5]},
                      model=row[7])


def timeline(hours, buckets):
    rows = []
    for s in SESSIONS[1:]:
        r = random.Random(s.id)
        cells, state = [], None
        start = int(buckets * r.uniform(0.0, 0.45))
        for k in range(buckets):
            if k < start:
                cells.append(None)
                continue
            if state is None or r.random() < 0.12:
                state = r.choices(["working", "idle", "waiting"], [6, 3, 1])[0]
            cells.append(state)
        cells[-1] = STATE[s.id]
        step = hours * 3600 / buckets
        rows.append({"id": s.id, "name": s.name, "cells": cells, "first": start,
                     "secs": {k: cells.count(k) * step for k in ("working", "waiting", "idle")}})
    return NOW - hours * 3600, hours * 3600 / buckets, rows


def fake_stats():
    models = {"claude-opus-5-5": 5, "claude-sonnet-5-5": 8, "claude-haiku-5-5": 2, "gpt-demo": 3}
    days, files = {}, []
    for i in range(stats.DAYS):
        d = (date.today() - timedelta(days=i)).strftime("%Y-%m-%d")
        weekend = (date.today() - timedelta(days=i)).weekday() >= 5
        for hh in (9, 10, 11, 13, 14, 15, 16, 17, 20):
            if hh > time.localtime().tm_hour and i == 0:
                continue
            by = {}
            for m, w in models.items():
                n = int(w * rnd.uniform(20_000, 90_000) * (0.25 if weekend else 1))
                by[m] = [n, n // 3, n // 6, n // 2, 0, n * 6]
            files.append({"proj": rnd.choice(["checkout-api", "web-ui", "web-ui", "search-index", "docs-site",
                                              "load-test"]), "acc": {f"{d}|{hh:02d}": by}})
    from hub import prices
    return stats.aggregate(files, prices.load())


core.load_sessions = lambda: list(SESSIONS)
core.load_history = lambda: []
core.panes = lambda: {s.pane_id: True for s in SESSIONS}
core.status_of = lambda s, alive=True: STATE[s.id]
core.usage_of = usage_of
core.tail_text = tail_text
core.sync_sessions = lambda: False
core.record_states = lambda cur: None
core.hub_exists = lambda: True
core.right_pane = lambda: "%2"
core.refresh_profiles = lambda: None
core.timeline = timeline
core.list_history = lambda: [
    core.Past("claude", "p1", f"{HOME}/work/shop/checkout-api", NOW - 3 * 3600, "결제 실패 시 재시도 로직 추가해줘", ""),
    core.Past("codex", "p2", f"{HOME}/work/shop/search-index", NOW - 26 * 3600, "검색 랭킹 테스트가 왜 깨지는지 봐줘", ""),
    core.Past("claude", "p3", f"{HOME}/work/docs-site", NOW - 50 * 3600, "README 설치 절차 최신화", ""),
]
core.usage_limits = lambda: [
    core.Limit("claude", "claude", [("5h", 62.0, NOW + 2.4 * 3600), ("7d", 38.0, NOW + 3.2 * 86400)], NOW),
    core.Limit("codex", "codex", [("5h", 21.0, NOW + 3.9 * 3600), ("7d", 9.0, NOW + 5.1 * 86400)], NOW),
]
stats.collect = fake_stats


async def shoot(app, name: str, size: tuple[int, int], wait: float = 3.2, keys: tuple[str, ...] = ()) -> None:
    async with app.run_test(size=size) as pilot:
        await pilot.pause(wait)
        for k in keys:
            await pilot.press(k)
            await pilot.pause(0.3)
        (OUT / f"{name}.svg").write_text(app.export_screenshot(title=f"agent-hub / {name}"))
        print("wrote", OUT / f"{name}.svg")


def main() -> None:
    from hub.live import LiveApp
    from hub.overview import OverviewApp
    from hub.sidebar import HubApp
    from hub.timeline import TimelineApp
    from hub.usage import UsageApp

    OUT.mkdir(exist_ok=True)
    asyncio.run(shoot(HubApp(), "sidebar", (40, 52), keys=("down", "down")))
    asyncio.run(shoot(OverviewApp(), "overview", (112, 30), wait=6))
    asyncio.run(shoot(LiveApp(), "live", (112, 30), wait=9))
    asyncio.run(shoot(UsageApp(), "usage", (112, 52), wait=6))
    asyncio.run(shoot(TimelineApp(), "timeline", (112, 24)))


if __name__ == "__main__":
    main()
