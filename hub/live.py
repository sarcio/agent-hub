"""Live feed: ambient full-screen view. New output lines of every session scroll by in real time."""
from __future__ import annotations

import time
from collections import deque

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import RichLog, Static

from . import core
from .overview import NOISE
from .sidebar import STATE_VIEW

SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
BARS = "▁▂▃▄▅▆▇█"
PALETTE = ["cyan", "dark_orange", "green", "magenta", "yellow", "deep_sky_blue1", "spring_green2", "hot_pink"]
HIST = 40


class LiveApp(App):
    CSS = """
    Screen { background: ansi_default; }
    #head { height: 1; background: $primary-darken-2; padding: 0 1; text-style: bold; }
    #feed { height: 1fr; padding: 0 1; background: ansi_default; scrollbar-size: 0 0; }
    #bars { height: auto; padding: 0 1; border-top: solid $primary-darken-2; }
    """
    BINDINGS = [Binding("q,ㅂ,escape", "quit", "닫기")]

    def __init__(self) -> None:
        super().__init__()
        self.seen: dict[str, set[str]] = {}
        self.hist: dict[str, deque[int]] = {}
        self.color: dict[str, str] = {}
        self.total = 0
        self.tick = 0

    def compose(self) -> ComposeResult:
        yield Static("", id="head")
        yield RichLog(id="feed", wrap=False, highlight=False, markup=False, max_lines=2000)
        yield Static("", id="bars")

    def on_mount(self) -> None:
        self.set_interval(0.15, self.animate)
        self.set_interval(0.8, self.poll)
        self.poll()

    def _col(self, sid: str) -> str:
        if sid not in self.color:
            self.color[sid] = PALETTE[len(self.color) % len(PALETTE)]
        return self.color[sid]

    def poll(self) -> None:
        feed = self.query_one("#feed", RichLog)
        alive = core.panes()
        width = max(40, self.size.width - 4)
        self.rows = []
        for s in core.load_sessions():
            st = core.status_of(s, alive.get(s.pane_id, False))
            self.rows.append((s, st))
            if st == "exited":
                continue
            try:
                lines = [ln.rstrip() for ln in core.tail_text(s, 40).splitlines() if not NOISE.match(ln)]
            except Exception:  # noqa: BLE001
                continue
            prev = self.seen.get(s.id)
            cur = set(lines)
            new = [] if prev is None else [ln for ln in lines if ln not in prev]  # first sight: don't dump history
            self.seen[s.id] = cur | (prev or set()) if len(cur | (prev or set())) < 600 else cur
            self.hist.setdefault(s.id, deque([0] * HIST, maxlen=HIST)).append(len(new))
            tag = s.name[:12].ljust(12)
            now = time.strftime("%H:%M:%S")
            for ln in new[-12:]:
                t = Text()
                t.append(now + " ", style="grey42")
                t.append(tag, style=f"bold {self._col(s.id)}")
                t.append(" │ ", style="grey42")
                t.append(ln.strip()[: width - 28], style="grey85" if st == "working" else "grey62")
                feed.write(t)
                self.total += 1
        self.draw_bars()

    def draw_bars(self) -> None:
        out = Text()
        for s, st in getattr(self, "rows", []):
            icon, color, _ = STATE_VIEW[st]
            h = self.hist.get(s.id, deque([0] * HIST))
            peak = max(max(h), 3)
            out.append(f"{icon} ", style=color)
            out.append(s.name[:12].ljust(12) + " ", style=f"bold {self._col(s.id)}")
            for v in h:
                out.append(BARS[min(7, round(v / peak * 7))] if v else "▁", style=self._col(s.id) if v else "grey30")
            out.append("\n")
        self.query_one("#bars", Static).update(out)

    def animate(self) -> None:
        self.tick += 1
        rows = getattr(self, "rows", [])
        n = {k: sum(1 for _, st in rows if st == k) for k in STATE_VIEW}
        head = Text()
        head.append(f" {SPIN[self.tick % len(SPIN)]} AGENT HUB LIVE  ", style="bold")
        head.append(time.strftime("%H:%M:%S"), style="bold")
        head.append(f"   ● 작업 {n['working']}  ◆ 대기 {n['waiting']}  ✓ 완료 {n['idle']}   lines {self.total}")
        self.query_one("#head", Static).update(head)


def run() -> None:
    LiveApp().run()
