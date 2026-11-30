"""Overview popup: every running session at a glance, grouped by what needs attention."""
from __future__ import annotations

import re
import time
from collections import deque

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Static

from . import core
from .sidebar import STATE_VIEW, age, short_path

ORDER = ["waiting", "working", "idle", "exited"]  # needs-me first
GROUP = {"waiting": "입력 대기 — 확인 필요", "working": "작업 중", "idle": "완료 / 대기", "exited": "종료됨"}
NOISE = re.compile(r"^[\s─━│┃╭╮╰╯┌┐└┘├┤▌▐█▀▄>?·•\-─]*$")


SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
BARS = "▁▂▃▄▅▆▇█"
HIST = 24


def preview(s: core.Session, n: int = 2) -> list[str]:
    try:
        lines = core.tail_text(s, 30).splitlines()
    except Exception:  # noqa: BLE001
        return []
    good = [ln.strip() for ln in lines if not NOISE.match(ln)]
    return good[-n:]


class OverviewApp(App):
    CSS = """
    #head { background: $primary-darken-2; padding: 0 1; text-style: bold; }
    #body { padding: 1 2; }
    #hint { dock: bottom; height: 1; color: $text-muted; padding: 0 1; }
    """
    BINDINGS = [Binding("q,ㅂ,escape", "quit", "닫기"),
                Binding("up,k,ㅏ", "move(-1)"), Binding("down,j,ㅓ", "move(1)"),
                Binding("enter", "open", "열기")]

    def __init__(self) -> None:
        super().__init__()
        self.items: list[tuple[core.Session, str]] = []
        self.cursor = 0
        self.tick = 0
        self.prev: dict[str, list[str]] = {}
        self.hist: dict[str, deque[int]] = {}
        self.pv: dict[str, list[str]] = {}
        self.flash: dict[str, float] = {}  # session id -> time of last new output

    def compose(self) -> ComposeResult:
        yield Static("", id="head")
        with VerticalScroll():
            yield Static("", id="body")
        yield Static("↑↓ 이동 · ⏎ 해당 세션 열기 · q/Esc 닫기", id="hint")

    def on_mount(self) -> None:
        self.poll()
        self.set_interval(1.0, self.poll)
        self.set_interval(0.12, self.animate)

    def animate(self) -> None:
        self.tick += 1
        self.refresh_view()

    def poll(self) -> None:
        """Data pass: sample every session's output; remember how much is new."""
        alive = core.panes()
        self.items = [(s, core.status_of(s, alive.get(s.pane_id, False))) for s in core.load_sessions()]
        self.items.sort(key=lambda r: (ORDER.index(r[1]), r[0].role != "admin", r[0].created))
        for s, st in self.items:
            lines = preview(s, 3) if st != "exited" else []
            new = len([ln for ln in lines if ln not in self.prev.get(s.id, [])]) if s.id in self.prev else 0
            self.prev[s.id] = lines
            self.pv[s.id] = lines
            self.hist.setdefault(s.id, deque([0] * HIST, maxlen=HIST)).append(new)
            if new:
                self.flash[s.id] = time.time()

    def refresh_view(self) -> None:
        rows = self.items
        self.cursor = max(0, min(self.cursor, len(rows) - 1))
        counts = {k: sum(1 for _, st in rows if st == k) for k in ORDER}
        head = Text(" 전체 현황  ", style="bold")
        for k in ORDER[:3]:
            icon, color, label = STATE_VIEW[k]
            head.append(f" {icon} {label} {counts[k]} ", style=f"bold {color}")
        self.query_one("#head", Static).update(head)

        out = Text()
        if not rows:
            out.append("실행 중인 세션이 없습니다.", style="dim")
        last = None
        for i, (s, st) in enumerate(rows):
            icon, color, label = STATE_VIEW[st]
            if st != last:
                if last is not None:
                    out.append("\n")
                out.append(f"▌{GROUP[st]} ({counts[st]})\n", style=f"bold {color}")
                last = st
            sel = i == self.cursor
            bg = " on grey23" if sel else ""
            if st == "working":
                icon = SPIN[(self.tick + i * 3) % len(SPIN)]
            elif st == "waiting" and self.tick // 4 % 2:
                icon = " "  # blink: needs attention
            out.append(("▌" if sel else " ") + f" {icon} ", style=color + bg)
            out.append(("⚙ " if s.role == "admin" else "") + s.name, style="bold" + bg)
            out.append(f"  {s.profile or s.llm}  {short_path(s.cwd, 36)}  {age(s.created)}  ", style="dim" + bg)
            h = self.hist.get(s.id, [])
            pk = max(max(h, default=0), 2)
            for v in h:
                out.append(BARS[min(7, round(v / pk * 7))] if v else "▁", style=color if v else "grey30")
            out.append("\n")
            fresh = time.time() - self.flash.get(s.id, 0) < 2
            for ln in self.pv.get(s.id, [])[-2:]:
                out.append("      " + ln[:110] + "\n", style="bold white" if fresh else "grey62")
        self.query_one("#body", Static).update(out)

    def action_move(self, d: int) -> None:
        if self.items:
            self.cursor = (self.cursor + d) % len(self.items)
            self.refresh_view()

    def action_open(self) -> None:
        if self.items:
            core.show(self.items[self.cursor][0].pane_id)
        self.exit()


def run() -> None:
    OverviewApp().run()
