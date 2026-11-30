"""Activity timeline popup: one bar per session showing working / waiting / idle over time."""
from __future__ import annotations

import time

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Static

from . import core

RANGES = {"1": 1, "2": 6, "3": 24}
# state -> (glyph, color); None = session did not exist
CELL = {"working": ("█", "yellow"), "waiting": ("█", "red"), "idle": ("▄", "green"),
        "exited": ("▁", "grey50"), None: ("·", "grey23")}
LABEL = {"working": "작업", "waiting": "대기", "idle": "유휴"}


def render(hours: float, width: int) -> Text:
    width = max(20, width)
    t0, step, rows = core.timeline(hours, width)
    out = Text()
    if not rows:
        out.append("\n  아직 기록이 없습니다. 사이드바가 켜져 있는 동안 상태 변화가 쌓입니다.", style="dim")
        return out
    for r in rows:
        out.append(f"{r['name']}", style="bold")
        stats = "  ".join(f"{LABEL[k]} {core.fmt_dur(r['secs'][k])}" for k in ("working", "waiting", "idle") if r["secs"].get(k))
        out.append(f"   {stats}\n", style="dim")
        for c in r["cells"]:
            g, col = CELL.get(c, CELL[None])
            out.append(g, style=col)
        out.append("\n\n")
    # time axis
    axis = [" "] * width
    every = max(10, width // 6)
    fmt = "%H:%M" if hours <= 24 else "%m/%d"
    for k in range(0, width - 5, every):
        for j, ch in enumerate(time.strftime(fmt, time.localtime(t0 + k * step))):
            axis[k + j] = ch
    out.append("".join(axis) + "\n", style="dim")
    out.append("█ ", style="yellow"); out.append("작업 중   ", style="dim")
    out.append("█ ", style="red"); out.append("입력 대기   ", style="dim")
    out.append("▄ ", style="green"); out.append("유휴   ", style="dim")
    out.append("· ", style="grey23"); out.append("세션 없음", style="dim")
    return out


class TimelineApp(App):
    CSS = """
    #head { background: $primary-darken-2; padding: 0 1; text-style: bold; }
    #body { padding: 1 2; }
    #hint { dock: bottom; height: 1; color: $text-muted; padding: 0 1; }
    """
    BINDINGS = [Binding("q,ㅂ,escape", "quit", "닫기"),
                Binding("1", "range('1')"), Binding("2", "range('2')"), Binding("3", "range('3')")]

    def __init__(self) -> None:
        super().__init__()
        self.hours = RANGES["2"]

    def compose(self) -> ComposeResult:
        yield Static("", id="head")
        with VerticalScroll():
            yield Static("", id="body")
        yield Static("1: 1시간 · 2: 6시간 · 3: 24시간 · q/Esc 닫기", id="hint")

    def on_mount(self) -> None:
        self.refresh_view()
        self.set_interval(2.0, self.refresh_view)

    def action_range(self, k: str) -> None:
        self.hours = RANGES[k]
        self.refresh_view()

    def refresh_view(self) -> None:
        w = self.size.width - 4
        self.query_one("#head", Static).update(f" 활동 타임라인 · 최근 {self.hours}시간")
        self.query_one("#body", Static).update(render(self.hours, w))


def run() -> None:
    TimelineApp().run()
