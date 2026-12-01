"""Shared live-activity pieces for the popups: spinner, sparkline, and a sampler of session output."""
from __future__ import annotations

import re
import time
from collections import deque

from rich.text import Text

from . import core

SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
BARS = "▁▂▃▄▅▆▇█"
NOISE = re.compile(r"^[\s─━│┃╭╮╰╯┌┐└┘├┤▌▐█▀▄>?\u00b7•\-]*$")  # blank lines, borders, prompts


def spinner(tick: int, phase: int = 0) -> str:
    return SPIN[(tick + phase * 3) % len(SPIN)]


def meaningful(text: str) -> list[str]:
    """Lines of a pane capture worth showing (drops blanks and box-drawing borders)."""
    return [ln.strip() for ln in text.splitlines() if not NOISE.match(ln)]


def spark(out: Text, hist, color: str, floor: int = 2) -> None:
    """Append a sparkline of `hist` (counts per tick) to `out`."""
    peak = max(max(hist, default=0), floor)
    for v in hist:
        out.append(BARS[min(7, round(v / peak * 7))] if v else BARS[0], style=color if v else "grey30")


class Activity:
    """Samples every session's pane and tracks how much new output each one produces.

    sample() does the slow tmux calls and is meant for a worker thread; apply() publishes the result
    and must run on the UI thread, so the render code never sees half-updated state.
    """

    def __init__(self, hist: int = 24, tail: int = 40) -> None:
        self.n, self.tail = hist, tail
        self.rows: list[tuple[core.Session, str]] = []
        self.hist: dict[str, deque[int]] = {}
        self.lines: dict[str, list[str]] = {}   # latest meaningful lines per session
        self.fresh: dict[str, float] = {}       # time of the last new output per session
        self._seen: dict[str, set[str]] = {}    # worker-only

    def sample(self) -> dict:
        alive = core.panes()
        rows = [(s, core.status_of(s, alive.get(s.pane_id, False))) for s in core.load_sessions()]
        lines: dict[str, list[str]] = {}
        new: dict[str, list[str]] = {}
        for s, st in rows:
            if st == "exited":
                continue
            try:
                cur = meaningful(core.tail_text(s, self.tail))
            except Exception:  # noqa: BLE001 - pane vanished between the two tmux calls
                continue
            seen = self._seen.get(s.id)
            new[s.id] = [] if seen is None else [ln for ln in cur if ln not in seen]  # first sight: no backlog
            merged = set(cur) | (seen or set())
            self._seen[s.id] = merged if len(merged) < 600 else set(cur)
            lines[s.id] = cur
        return {"rows": rows, "lines": lines, "new": new}

    def apply(self, snap: dict) -> None:
        self.rows = snap["rows"]
        self.lines = snap["lines"]
        now = time.time()
        for sid, new in snap["new"].items():
            self.hist.setdefault(sid, deque([0] * self.n, maxlen=self.n)).append(len(new))
            if new:
                self.fresh[sid] = now

    def count(self, state: str) -> int:
        return sum(1 for _, st in self.rows if st == state)


class Polling:
    """Mixin for an App with `self.act`: polls Activity in a worker thread, never overlapping."""
    _polling = False

    def poll(self) -> None:
        if self._polling:
            return
        self._polling = True
        self.run_worker(self._poll, thread=True, group="poll")

    def _poll(self) -> None:
        try:
            snap = self.act.sample()
            self.call_from_thread(self._polled, snap)
        finally:
            self._polling = False

    def _polled(self, snap: dict) -> None:
        self.act.apply(snap)
        self.on_polled(snap)

    def on_polled(self, snap: dict) -> None:  # hook
        pass
