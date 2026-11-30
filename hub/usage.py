"""Usage dashboard popup: token history (daily / by model / by project / today by hour) + agents working live."""
from __future__ import annotations

import time
from collections import deque
from datetime import date, timedelta

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Static

from . import core, stats
from .overview import preview
from .sidebar import STATE_VIEW, age, short_model

SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
BARS = "▁▂▃▄▅▆▇█"
PALETTE = ["dark_orange", "cyan", "green", "magenta", "yellow", "deep_sky_blue1", "hot_pink", "spring_green2"]
WD = "월화수목금토일"


class UsageApp(App):
    CSS = """
    Screen { background: ansi_default; }
    #head { height: 1; background: $primary-darken-2; padding: 0 1; text-style: bold; }
    #body { padding: 1 2; }
    #hint { dock: bottom; height: 1; color: $text-muted; padding: 0 1; }
    """
    BINDINGS = [Binding("q,ㅂ,escape", "quit", "닫기"), Binding("r,ㄱ", "reload", "다시 집계")]

    def __init__(self) -> None:
        super().__init__()
        self.data: dict | None = None
        self.loading = True
        self.tick = 0
        self.rows: list[tuple[core.Session, str]] = []
        self.hist: dict[str, deque[int]] = {}
        self.prev: dict[str, list[str]] = {}
        self.color: dict[str, str] = {}

    def compose(self) -> ComposeResult:
        yield Static("", id="head")
        with VerticalScroll():
            yield Static("", id="body")
        yield Static("r 다시 집계 · q/Esc 닫기 · 토큰 = 입력+출력+캐시쓰기", id="hint")

    def on_mount(self) -> None:
        self.action_reload()
        self.set_interval(1.0, self.poll)
        self.set_interval(0.12, self.animate)
        self.set_interval(60.0, self.action_reload)

    def action_reload(self) -> None:
        self.loading = True
        self.run_worker(self._collect, thread=True, exclusive=True, group="stats")

    def _collect(self) -> None:
        d = stats.collect()
        self.call_from_thread(self._set, d)

    def _set(self, d: dict) -> None:
        self.data, self.loading = d, False

    def poll(self) -> None:
        alive = core.panes()
        self.rows = [(s, core.status_of(s, alive.get(s.pane_id, False))) for s in core.load_sessions()]
        for s, st in self.rows:
            lines = preview(s, 3) if st != "exited" else []
            new = len([ln for ln in lines if ln not in self.prev.get(s.id, [])]) if s.id in self.prev else 0
            self.prev[s.id] = lines
            self.hist.setdefault(s.id, deque([0] * 30, maxlen=30)).append(new)

    def _mc(self, model: str, order: list[str]) -> str:
        return PALETTE[order.index(model) % len(PALETTE)] if model in order else "grey50"

    def animate(self) -> None:
        self.tick += 1
        d = self.data
        out = Text()
        n_work = sum(1 for _, st in self.rows if st == "working")
        head = Text(f" {SPIN[self.tick % 10]} 사용 현황  ", style="bold")
        head.append(f"● 작업 중 {n_work}  ", style="bold yellow")
        if self.loading:
            head.append("집계 중…", style="dim")
        self.query_one("#head", Static).update(head)

        if d:
            days = d["days"]
            today = date.today()
            span = [(today - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(stats.DAYS - 1, -1, -1)]
            tot = {k: sum(days.get(k, {}).values()) for k in span}
            models: dict[str, int] = {}
            for k in span:
                for m, n in days.get(k, {}).items():
                    models[m] = models.get(m, 0) + n
            order = sorted(models, key=lambda m: -models[m])
            t_today, t_7d, t_all = tot[span[-1]], sum(tot[k] for k in span[-7:]), sum(tot.values())
            out.append("오늘 ", style="dim"); out.append(core.fmt_tok(t_today) + "   ", style="bold")
            out.append("7일 ", style="dim"); out.append(core.fmt_tok(t_7d) + "   ", style="bold")
            out.append(f"{stats.DAYS}일 ", style="dim"); out.append(core.fmt_tok(t_all) + "\n\n", style="bold")

            # daily stacked bars
            out.append("▌일별 토큰\n", style="bold cyan")
            W = max(20, self.size.width - 30)
            peak = max(max(tot.values()), 1)
            for k in span:
                dt = date.fromisoformat(k)
                out.append(f"{k[5:]} {WD[dt.weekday()]} ", style="bold" if k == span[-1] else "dim")
                cells = 0
                for m in order:
                    n = days.get(k, {}).get(m, 0)
                    w = round(n / peak * W)
                    if n and not w:
                        w = 1
                    out.append("█" * w, style=self._mc(m, order))
                    cells += w
                out.append(" " * (W - cells) + f" {core.fmt_tok(tot[k]):>7}\n", style="dim")
            out.append("\n")

            # model share
            out.append("▌모델별 (14일)\n", style="bold cyan")
            for m in order[:6]:
                pct = 100 * models[m] / max(t_all, 1)
                out.append("  ██ ", style=self._mc(m, order))
                out.append(f"{short_model(m):<22}", style="bold")
                out.append("█" * round(pct / 100 * 24), style=self._mc(m, order))
                out.append(f" {pct:4.1f}%  {core.fmt_tok(models[m])}\n", style="dim")
            out.append("\n")

            # projects (7d)
            out.append("▌프로젝트별 (7일)\n", style="bold cyan")
            top = sorted(d["proj"].items(), key=lambda kv: -kv[1])[:6]
            pk = max([n for _, n in top] + [1])
            for name, n in top:
                out.append(f"  {name[:22]:<22}", style="bold")
                out.append("█" * max(1, round(n / pk * 24)), style="cyan")
                out.append(f" {core.fmt_tok(n)}\n", style="dim")
            out.append("\n")

            # today by hour
            out.append("▌오늘 시간대별\n  ", style="bold cyan")
            hp = max(max(d["hours"]), 1)
            nowh = time.localtime().tm_hour
            for h, v in enumerate(d["hours"]):
                out.append(BARS[min(7, round(v / hp * 7))] if v else "▁", style=("yellow" if h == nowh else "cyan") if v else "grey30")
            out.append("\n  0         6         12        18      23\n\n", style="dim")

        # agents working (live)
        out.append("▌지금 일하는 에이전트\n", style="bold cyan")
        if not self.rows:
            out.append("  실행 중인 세션이 없습니다.\n", style="dim")
        for i, (s, st) in enumerate(self.rows):
            icon, color, label = STATE_VIEW[st]
            if st == "working":
                icon = SPIN[(self.tick + i * 3) % 10]
            out.append(f"  {icon} ", style=color)
            out.append(f"{s.name[:16]:<16}", style="bold")
            h = self.hist.get(s.id, [])
            pk2 = max(max(h, default=0), 2)
            for v in h:
                out.append(BARS[min(7, round(v / pk2 * 7))] if v else "▁", style=color if v else "grey30")
            lines = self.prev.get(s.id, [])
            out.append("  " + (lines[-1][:60] if lines else label) + "\n", style="grey62")
        self.query_one("#body", Static).update(out)


def run() -> None:
    UsageApp().run()
