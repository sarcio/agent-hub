"""Live feed: ambient full-screen view. New output lines of every session scroll by in real time."""
from __future__ import annotations

import time

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import RichLog, Static

from . import fx
from .sidebar import STATE_VIEW

PALETTE = ["cyan", "dark_orange", "green", "magenta", "yellow", "deep_sky_blue1", "spring_green2", "hot_pink"]


class LiveApp(fx.Polling, App):
    CSS = """
    Screen { background: ansi_default; }
    #head { height: 1; background: $primary-darken-2; padding: 0 1; text-style: bold; }
    #feed { height: 1fr; padding: 0 1; background: ansi_default; scrollbar-size: 0 0; }
    #bars { height: auto; padding: 0 1; border-top: solid $primary-darken-2; }
    """
    BINDINGS = [Binding("q,ㅂ,escape", "quit", "닫기")]

    def __init__(self) -> None:
        super().__init__()
        self.act = fx.Activity(hist=40)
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

    def on_polled(self, snap: dict) -> None:
        feed = self.query_one("#feed", RichLog)
        width = max(40, self.size.width - 4)
        now = time.strftime("%H:%M:%S")
        for s, st in self.act.rows:
            for ln in snap["new"].get(s.id, [])[-12:]:
                t = Text()
                t.append(now + " ", style="grey42")
                t.append(s.name[:12].ljust(12), style=f"bold {self._col(s.id)}")
                t.append(" │ ", style="grey42")
                t.append(ln[: width - 28], style="grey85" if st == "working" else "grey62")
                feed.write(t)
                self.total += 1
        out = Text()
        for s, st in self.act.rows:
            icon, color, _ = STATE_VIEW[st]
            out.append(f"{icon} ", style=color)
            out.append(s.name[:12].ljust(12) + " ", style=f"bold {self._col(s.id)}")
            fx.spark(out, self.act.hist.get(s.id, []), self._col(s.id), floor=3)
            out.append("\n")
        self.query_one("#bars", Static).update(out)

    def animate(self) -> None:
        self.tick += 1
        head = Text()
        head.append(f" {fx.spinner(self.tick)} AGENT HUB LIVE  ", style="bold")
        head.append(time.strftime("%H:%M:%S"), style="bold")
        head.append(f"   ● 작업 {self.act.count('working')}  ◆ 대기 {self.act.count('waiting')}"
                    f"  ✓ 완료 {self.act.count('idle')}   lines {self.total}")
        self.query_one("#head", Static).update(head)


def run() -> None:
    LiveApp().run()
