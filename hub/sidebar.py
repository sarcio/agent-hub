"""Textual sidebar: session list living in the left tmux pane."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.widget import Widget
import shlex

from textual.widgets.option_list import Option
from textual.widgets import Button, Checkbox, Input, Label, OptionList, Select, Static

from . import core

STATE_VIEW = {
    "working": ("●", "yellow", "작업 중"),
    "waiting": ("◆", "red", "입력 대기"),
    "idle": ("✓", "green", "완료/대기"),
    "exited": ("✗", "grey50", "종료됨"),
}
ROW_H = 5
PAST_PREVIEW = 5
SIDEBAR_FALLBACK_W = 38


@dataclass
class Row:
    s: core.Session
    state: str
    usage: core.Usage


def short_path(p: str, width: int = 34) -> str:
    home = os.path.expanduser("~")
    if p.startswith(home):
        p = "~" + p[len(home):]
    return p if len(p) <= width else "…" + p[-(width - 1):]


def short_model(m: str) -> str:
    return m[len("claude-"):] if m.startswith("claude-") else m


def age(ts: float) -> str:
    d = int(time.time() - ts)
    if d < 60:
        return f"{d}s"
    if d < 3600:
        return f"{d // 60}m"
    if d < 86400:
        return f"{d // 3600}h{(d % 3600) // 60:02d}m"
    return f"{d // 86400}d"


class SessionList(Widget, can_focus=True):
    """Running sessions on top, past conversations below; Enter on a past one resumes it."""
    DEFAULT_CSS = "SessionList { height: auto; }"
    BINDINGS = [
        # 한글 자모(두벌식) 별칭: 한영 상태와 무관하게 동작
        Binding("up,k,ㅏ", "move(-1)", "위"),
        Binding("down,j,ㅓ", "move(1)", "아래"),
        Binding("enter", "open", "열기"),
        Binding("a,ㅁ", "admin", "어드민"),
        Binding("t,ㅅ", "timeline", "타임라인"),
        Binding("o,ㅐ", "overview", "전체 현황"),
        Binding("v,ㅍ", "live", "라이브"),
        Binding("u,ㅕ", "usage", "사용 현황"),
        Binding("n,ㅜ", "new", "새 세션"),
        Binding("x,ㅌ", "kill", "세션 닫기"),
        Binding("r,ㄱ", "rename", "이름"),
        Binding("q,ㅂ", "detach", "나가기"),
        Binding("Q,ㅃ,ctrl+q", "quit_all", "허브 종료"),
    ]
    cursor = reactive(0)

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[Row] = []
        self.past: list[core.Past] = []
        self.show_all = False           # past conversations: recent few by default
        self._offsets: list[int] = []   # y offset of every selectable item
        self._heights: list[int] = []

    # ---- data
    def reload(self) -> None:
        if core.sync_sessions():  # a session vanished -> it now belongs to the history
            self.load_past()
        alive = core.panes()
        self.rows = [Row(s, core.status_of(s, alive.get(s.pane_id, False)), core.usage_of(s))
                     for s in sorted(core.load_sessions(), key=lambda x: x.role != "admin")]  # admin pinned on top
        core.record_states([(r.s.id, r.s.name, r.state) for r in self.rows])
        self.cursor = max(0, min(self.cursor, len(self.items()) - 1))
        self.refresh(layout=True)

    def load_past(self) -> None:
        self.run_worker(self._load_past, thread=True, exclusive=True, group="past")

    def _load_past(self) -> None:
        past = core.list_history()
        self.app.call_from_thread(self._set_past, past)

    def _set_past(self, past: list[core.Past]) -> None:
        self.past = past
        self.refresh(layout=True)

    def items(self) -> list[tuple[str, object]]:
        mine = core.load_sessions()
        used_c = {x.claude_uuid for x in mine if x.claude_uuid}
        used_x = {x.codex_file for x in mine if x.codex_file}
        past = [p for p in self.past if p.sid not in used_c and p.file not in used_x]
        shown = past if self.show_all else past[:PAST_PREVIEW]
        out: list[tuple[str, object]] = [("s", r) for r in self.rows] + [("p", p) for p in shown]
        if len(past) > PAST_PREVIEW:
            out.append(("m", len(past) - PAST_PREVIEW))  # "show more / fold" row
        return out

    def current(self):
        it = self.items()
        return it[self.cursor] if it else None

    # ---- render
    def render(self) -> Text:
        out = Text()
        items = self.items()
        self._offsets, self._heights = [], []
        y = 0
        sep = [(" " + "─" * max(8, (self.size.width or SIDEBAR_FALLBACK_W) - 2), "grey30")]  # card divider

        def emit(parts: list[tuple[str, str]]) -> None:
            nonlocal y
            for txt, st in parts:
                out.append(txt, style=st)
            out.append("\n")
            y += 1

        if not items:
            return Text("\n  세션도 지난 대화도 없습니다.\n  n 으로 새로 만드세요.", style="dim")
        shown = core.right_pane() if core.hub_exists() else ""
        n_run = len(self.rows)
        for i, (kind, obj) in enumerate(items):
            if i == 0 and n_run:
                emit([(f" ▌실행 중 ({n_run})", "bold black on cyan")])
            if i == n_run:
                emit([("", "")] if n_run else [])
                emit([(" ▌지난 대화 · ⏎ 이어하기", "bold black on cyan")])
            sel = i == self.cursor
            focused = self.has_focus
            bg = ("on grey23" if focused else "on grey42") if sel else ""
            mark = ("▌" if focused else "▏") if sel else " "
            self._offsets.append(y)
            if kind == "s":
                r: Row = obj  # type: ignore[assignment]
                icon, color, label = STATE_VIEW[r.state]
                on_right = "▶" if r.s.pane_id == shown else " "
                u = r.usage
                bits = [f"{core.fmt_tok(u.total)} tok" if u.total else ""]
                if u.ctx:
                    bits.append(f"ctx {u.ctx_pct:.0f}%" if u.ctx_pct is not None else f"ctx {core.fmt_tok(u.ctx)}")
                bits.append(age(r.s.created))
                llm_color = "dark_orange" if r.s.llm == "claude" else "cyan"
                model = f" · {short_model(u.model)}" if u.model else ""
                name = ("⚙ " if r.s.role == "admin" else "") + r.s.name
                room = (self.size.width or SIDEBAR_FALLBACK_W) - 4 - len(label)
                name = name if len(name) <= room else name[:max(1, room - 1)] + "…"
                inner = (self.size.width or SIDEBAR_FALLBACK_W) - 5  # room after the 3-column indent
                who = (r.s.profile or r.s.llm)
                lines = [
                    [(mark, "cyan"), (on_right, "bold cyan"), (f"{icon} ", color), (name, "bold"), (f"  {label}", color)],
                    [(mark, "cyan"), ("   ", ""), (short_path(r.s.cwd, inner), "dim")],
                    [(mark, "cyan"), ("   ", ""), (who, llm_color), ((model)[:max(0, inner - len(who))], "dim")],
                    [(mark, "cyan"), ("   ", ""), ("  ·  ".join(b for b in bits if b)[:inner], "dim")],
                    sep,
                ]
            elif kind == "m":
                label = "▾ 접기" if self.show_all else f"▸ 더 보기 ({obj}개)"
                lines = [[(mark, "cyan"), ("  ", ""), (label, "bold")], []]
            else:
                p: core.Past = obj  # type: ignore[assignment]
                llm_color = "dark_orange" if p.llm == "claude" else "cyan"
                prompt = p.prompt if len(p.prompt) <= 32 else p.prompt[:31] + "…"
                lines = [
                    [(mark, "cyan"), ("  ○ ", "grey50"), (prompt or "(내용 없음)", "bold")],
                    [(mark, "cyan"), ("    ", ""), (p.profile or p.llm, llm_color),
                     (f"  {age(p.mtime)}  {short_path(p.cwd, max(8, (self.size.width or SIDEBAR_FALLBACK_W) - 16 - len(p.profile or p.llm)))}", "dim")],
                    sep,
                ]
            self._heights.append(len(lines))
            for ln in lines:
                if ln is sep:  # keep the selection highlight off the divider
                    emit(sep)
                else:
                    emit([(t, f"{st} {bg}".strip()) for t, st in ln])
        return out

    def _model_lines(self, u: core.Usage, mark: str) -> list[list[tuple[str, str]]]:
        """Cumulative tokens per model, packed into at most 2 lines; the model in use is bold."""
        if not u.by_model:
            return []
        width = (self.size.width or SIDEBAR_FALLBACK_W) - 5
        lines: list[list[tuple[str, str]]] = [[]]
        used = 0
        shown = 0
        items = sorted(u.by_model.items(), key=lambda kv: -kv[1])
        for name, n in items:
            label = f"{short_model(name)} {core.fmt_tok(n)}"
            if lines[-1] and used + len(label) > width:
                if len(lines) == 2:
                    lines[-1].append(("…", "dim"))
                    break
                lines.append([])
                used = 0
            lines[-1] += [(label, "bold" if name == u.model else ""), ("  ", "")]
            used += len(label) + 2
            shown += 1
        return [[(mark, "cyan"), ("   ", "")] + ln for ln in lines if ln]

    def _reveal(self) -> None:
        if self._offsets and self.cursor < len(self._offsets) and self.parent is not None:
            from textual.geometry import Region
            self.parent.scroll_to_region(Region(0, self._offsets[self.cursor], 1, self._heights[self.cursor]),
                                         animate=False)

    def on_click(self, event) -> None:
        for i in reversed(range(len(self._offsets))):
            if event.y >= self._offsets[i]:
                if event.y < self._offsets[i] + self._heights[i]:
                    self.cursor = i
                    if event.chain >= 2:  # single click only selects (and keeps focus here); double click opens
                        self.action_open()
                return

    def _focus_changed(self, on: bool) -> None:
        title = self.app.query_one("#title", Static)
        title.set_class(not on, "idle")
        self.app.set_class(not on, "blurred")
        title.update(" ● Agent Hub · 키 입력 가능" if on else " ○ Agent Hub · F2 로 돌아오기")
        self.refresh()

    def on_focus(self) -> None:
        self._focus_changed(True)

    def on_blur(self) -> None:
        self._focus_changed(False)

    def watch_cursor(self) -> None:
        self.refresh()
        self.call_after_refresh(self._reveal)

    # ---- actions
    def action_move(self, d: int) -> None:
        n = len(self.items())
        if n:
            self.cursor = (self.cursor + d) % n

    def action_open(self) -> None:
        cur = self.current()
        if not cur:
            return
        kind, obj = cur
        if kind == "m":
            self.show_all = not self.show_all
            if not self.show_all:  # folding: keep the cursor on the "more" row, not on a conversation
                self.cursor = len(self.items()) - 1
            self.refresh(layout=True)
            return
        if kind == "s":
            core.show(obj.s.pane_id)  # type: ignore[attr-defined]
            self.reload()
            return
        p: core.Past = obj  # type: ignore[assignment]
        if time.time() - p.mtime < 60:
            self.app.push_screen(
                ConfirmScreen("방금까지 쓰던 대화입니다.\n다른 창에서 열려 있으면 먼저 종료하세요.\n그래도 이어할까요?"),
                lambda ok: ok and self._resume(p))
        else:
            self._resume(p)

    def _resume(self, p: core.Past) -> None:
        prof = p.profile or p.llm
        use_chrome, _, rest = core.parse_args(core.default_args(prof, p.cwd))
        args = core.join_args(p.llm, use_chrome, "", rest)  # keep the conversation's own model
        try:
            s = core.create_session("", prof, p.cwd, args, resume=p.sid,
                                    codex_file=p.file if p.llm == "codex" else "")
        except Exception as e:  # noqa: BLE001
            self.app.notify(str(e), severity="error")
            return
        self.reload()
        self.cursor = len(self.rows) - 1
        core.show(s.pane_id)

    def action_timeline(self) -> None:
        core.popup("timeline")

    def action_overview(self) -> None:
        core.popup("overview")

    def action_usage(self) -> None:
        core.popup("usage")

    def action_live(self) -> None:
        core.popup("live")

    def action_admin(self) -> None:
        try:
            s = core.ensure_admin()
        except Exception as e:  # noqa: BLE001
            self.app.notify(str(e), severity="error")
            return
        self.reload()
        self.cursor = next((i for i, r in enumerate(self.rows) if r.s.id == s.id), 0)
        core.show(s.pane_id)

    def action_new(self) -> None:
        def done(res):
            if not res:
                return
            try:
                s = core.create_session(res["name"], res["profile"], res["cwd"], res["args"])
            except Exception as e:  # noqa: BLE001
                self.app.notify(str(e), severity="error")
                return
            self.reload()
            self.cursor = len(self.rows) - 1
            core.show(s.pane_id)

        self.app.push_screen(NewScreen(), done)

    def action_kill(self) -> None:
        cur = self.current()
        if not cur or cur[0] != "s":
            self.app.notify("실행 중인 세션만 종료할 수 있습니다", severity="warning")
            return
        r: Row = cur[1]  # type: ignore[assignment]

        def done(ok):
            if ok:
                core.kill_session(r.s)
                self.reload()
                self.load_past()

        warn = "⚠ 지금 작업 중입니다!\n" if r.state == "working" else ""
        msg = (f"'{r.s.name}' 세션만 닫습니다.\n{warn}"
               "(허브는 그대로 · 대화는 '지난 대화'에서\n다시 이어할 수 있어요)\n"
               "닫을까요?")
        self.app.push_screen(ConfirmScreen(msg, yes="닫기"), done)

    def action_rename(self) -> None:
        cur = self.current()
        if not cur or cur[0] != "s":
            return
        r: Row = cur[1]  # type: ignore[assignment]

        def done(name):
            if name:
                core.rename_session(r.s.id, name)
                self.reload()

        self.app.push_screen(RenameScreen(r.s.name), done)

    def action_detach(self) -> None:
        core.tmux("detach-client", "-s", core.HUB)

    def action_quit_all(self) -> None:
        n = sum(1 for r in self.rows if r.state != "exited")
        msg = ("허브를 완전히 종료합니다.\n"
               f"실행 중인 세션 {n}개도 모두 끝납니다.\n"
               "(대화 기록은 남아서 나중에 이어할 수 있어요)\n"
               "종료할까요?")
        self.app.push_screen(ConfirmScreen(msg, yes="허브 종료"), lambda ok: ok and core.tmux("kill-server"))


class UsagePanel(Static):
    """Plan usage (rate limits) per profile, at the bottom of the sidebar."""

    def __init__(self) -> None:
        super().__init__("", id="usage")
        self.limits: list[core.Limit] = []

    def load(self) -> None:
        self.run_worker(self._load, thread=True, exclusive=True, group="usage")

    def _load(self) -> None:
        limits = core.usage_limits()
        self.app.call_from_thread(self._set, limits)

    def _set(self, limits: list[core.Limit]) -> None:
        self.limits = limits
        self.update(self._render_text())

    @staticmethod
    def _bar(pct: float, n: int = 6) -> tuple[str, str]:
        filled = min(n, round(pct / 100 * n))
        return "█" * filled, "░" * (n - filled)

    @staticmethod
    def _left(resets: float | None, now: float) -> str:
        if not resets:
            return ""
        s = int(resets - now)
        d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
        return f"{d}일{h}시간" if d else f"{h}시간{m:02d}분" if h else f"{m}분"

    @staticmethod
    def _at(resets: float | None, now: float) -> str:
        """Absolute reset time: HH:MM within a day, else weekday + HH:MM."""
        if not resets:
            return ""
        t = time.localtime(resets)
        if resets - now < 86400:
            return time.strftime("%H:%M", t)
        return "월화수목금토일"[t.tm_wday] + time.strftime("%H:%M", t)

    def _render_text(self) -> Text:
        out = Text()
        out.append("─ 플랜 사용량 ─\n", style="bold cyan")
        now = time.time()
        names = {"5h": "5시간", "7d": "주간"}
        for lim in self.limits:
            out.append(f"{lim.name}\n", style="bold dark_orange" if lim.llm == "claude" else "bold cyan")
            stale = now - lim.ts > 1800
            shown = False
            for label, pct, resets in lim.windows:
                if pct is None or (resets and resets < now):  # window already reset: old number is meaningless
                    continue
                color = "grey50" if stale else ("green" if pct < 60 else "yellow" if pct < 85 else "red")
                full, rest = self._bar(pct)
                nm = names.get(label, label)
                out.append("  " + nm + " " * (5 - sum(2 if ord(c) > 127 else 1 for c in nm)) + " ", style="dim")
                out.append(full, style=color)
                out.append(rest, style="grey30")
                out.append(f" {pct:>3.0f}%", style=color)
                out.append(f" →{self._at(resets, now)} {self._left(resets, now)}" + ("~" if stale else "") + "\n", style="dim")
                shown = True
            if not shown:
                out.append("  –  세션을 시작하면 표시\n" if not lim.windows else "  –  리셋됨\n", style="dim")
        return out


class NewScreen(ModalScreen):
    DEFAULT_CSS = """
    NewScreen { align: center middle; }
    NewScreen > VerticalScroll { width: 34; height: auto; max-height: 100%; border: round cyan;
                                 padding: 0 1; background: $surface; }
    NewScreen Label { margin-top: 1; }
    NewScreen #title { margin-top: 0; text-style: bold; }
    NewScreen Button { width: 100%; margin-top: 1; }
    """
    BINDINGS = [Binding("escape", "dismiss(None)", "취소"), Binding("ctrl+o", "browse", "폴더 찾기")]

    def __init__(self) -> None:
        super().__init__()
        self.profiles = core.load_profiles()

    def compose(self) -> ComposeResult:
        recent = core.load_recent()
        default = recent[0] if recent else os.getcwd()
        opts = [(p.name if p.name == p.llm else f"{p.name} ({p.llm})", p.name) for p in self.profiles]
        with VerticalScroll():
            yield Label("새 세션", id="title")
            yield Label("프로필")
            yield Select(opts, allow_blank=False, value=opts[0][1], id="llm", compact=True)
            yield Label("디렉터리")
            yield Input(value=default, id="cwd", compact=True)
            yield Button("📁 폴더 찾아보기 (Ctrl+O)", id="browse", compact=True)
            if recent:
                yield Label("최근: " + "  ".join(os.path.basename(c) for c in recent[:4]), classes="dim")
            yield Label("모델")
            yield Select([("기본값", "")], allow_blank=False, id="model", compact=True)
            yield Checkbox("Chrome 연동 (--chrome)", id="chrome", compact=True)
            yield Label("기타 실행 옵션")
            yield Input(id="args", compact=True)
            yield Label("이름 (비우면 디렉터리명)")
            yield Input(id="name", compact=True)
            yield Button("만들기", variant="primary", id="ok", compact=True)

    def _profile(self) -> core.Profile:
        name = self.query_one("#llm", Select).value
        return next((p for p in self.profiles if p.name == name), self.profiles[0])

    def _llm(self) -> str:
        return self._profile().llm

    def _refill_args(self) -> None:
        llm = self._llm()
        cwd = self.query_one("#cwd", Input).value.strip()
        use_chrome, model, rest = core.parse_args(core.default_args(self._profile().name, cwd))
        opts = [("기본값", "")] + core.model_presets(llm)
        if model and model not in [v for _, v in opts]:
            opts.append((model, model))  # custom model remembered from a previous run
        sel = self.query_one("#model", Select)
        sel.set_options(opts)
        sel.value = model
        chrome = self.query_one("#chrome", Checkbox)
        chrome.disabled = llm != "claude"
        chrome.value = llm == "claude" and use_chrome
        self.query_one("#args", Input).value = rest

    def on_mount(self) -> None:
        self._refill_args()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "llm":
            self._refill_args()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "cwd":
            self._refill_args()

    def on_input_submitted(self, _event) -> None:
        self._submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "browse":
            self.action_browse()
        else:
            self._submit()

    def action_browse(self) -> None:
        inp = self.query_one("#cwd", Input)

        def done(path):
            if path:
                inp.value = path

        self.app.push_screen(DirPicker(inp.value.strip()), done)

    def _submit(self) -> None:
        llm = self._llm()
        extra = core.join_args(llm, self.query_one("#chrome", Checkbox).value,
                               self.query_one("#model", Select).value or "",
                               self.query_one("#args", Input).value)
        self.dismiss({"profile": self._profile().name, "cwd": self.query_one("#cwd", Input).value.strip(),
                      "name": self.query_one("#name", Input).value.strip(),
                      "args": extra})


class DirPicker(ModalScreen):
    """Folder browser: ⏎/→ enter, ←/⌫ up, s select this folder, ~ home, h hidden folders."""
    DEFAULT_CSS = """
    DirPicker { align: center middle; }
    DirPicker > Vertical { width: 34; height: 90%; border: round cyan; padding: 0 1; background: $surface; }
    DirPicker #cur { text-style: bold; color: cyan; }
    DirPicker OptionList { height: 1fr; border: none; padding: 0; }
    DirPicker .dim { color: $text-muted; }
    """
    BINDINGS = [
        Binding("escape", "cancel", "취소"),
        Binding("left,backspace", "up", "위로"),
        Binding("right", "enter", "들어가기"),
        Binding("s,ㄴ", "select", "선택"),
        Binding("~", "home", "홈"),
        Binding("h,ㅗ", "hidden", "숨김"),
        Binding("/", "filter", "검색"),
    ]

    def __init__(self, start: str) -> None:
        super().__init__()
        p = os.path.expanduser(start or "~")
        while p and not os.path.isdir(p):
            p = os.path.dirname(p) if os.path.dirname(p) != p else os.path.expanduser("~")
        self.path = os.path.abspath(p or os.path.expanduser("~"))
        self.hidden = False
        self.needle = ""

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("", id="cur")
            yield Input(placeholder="/ 이름으로 검색", id="filter", compact=True)
            yield OptionList(id="list")
            yield Label("⏎/→ 열기 · ←/⌫ 위로 · / 검색\ns 선택 · ~ 홈 · h 숨김 · Esc 취소", classes="dim")

    def on_mount(self) -> None:
        self._fill()
        self.query_one(OptionList).focus()

    def _fill(self, keep: str = "") -> None:
        self.query_one("#cur", Label).update(short_path(self.path, 30))
        ol = self.query_one(OptionList)
        ol.clear_options()
        ol.add_option(Option("✔ 이 폴더 선택", id="__sel__"))
        if os.path.dirname(self.path) != self.path:
            ol.add_option(Option("↑ .. 위로", id="__up__"))
        try:
            names = sorted((n for n in os.listdir(self.path) if self.hidden or not n.startswith(".")),
                           key=str.lower)
            dirs = [n for n in names if os.path.isdir(os.path.join(self.path, n))
                    and self.needle.lower() in n.lower()]
        except OSError:
            dirs = []
            self.app.notify("열 수 없는 폴더입니다", severity="warning")
        for n in dirs:
            ol.add_option(Option(f"▸ {n}"[:30], id=os.path.join(self.path, n)))
        idx = 0
        if keep:
            for i in range(ol.option_count):
                if ol.get_option_at_index(i).id == keep:
                    idx = i
        else:
            idx = ol.option_count - len(dirs) if dirs else 0  # land on the first folder, not on "select"
        ol.highlighted = idx

    def _go(self, path: str, keep: str = "") -> None:
        self.path = path
        self.needle = ""
        with self.prevent(Input.Changed):
            self.query_one("#filter", Input).value = ""
        self._fill(keep)
        self.query_one(OptionList).focus()

    def action_filter(self) -> None:
        self.query_one("#filter", Input).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.needle = event.value.strip()
        self._fill()

    def on_input_submitted(self, _event: Input.Submitted) -> None:
        self.query_one(OptionList).focus()  # ⏎ in the search box: go pick from the filtered list

    def action_cancel(self) -> None:
        if self.needle or self.query_one("#filter", Input).has_focus:
            self._go(self.path)  # first Esc clears the search, the next one closes the picker
        else:
            self.dismiss(None)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        oid = event.option.id
        if oid == "__sel__":
            self.dismiss(self.path)
        elif oid == "__up__":
            self.action_up()
        elif oid:
            self._go(oid)

    def action_up(self) -> None:
        parent = os.path.dirname(self.path)
        if parent != self.path:
            self._go(parent, keep=self.path)  # cursor lands on the folder we just left

    def action_enter(self) -> None:
        ol = self.query_one(OptionList)
        if ol.highlighted is not None:
            oid = ol.get_option_at_index(ol.highlighted).id
            if oid and not oid.startswith("__"):
                self._go(oid)

    def action_select(self) -> None:
        self.dismiss(self.path)

    def action_home(self) -> None:
        self._go(os.path.expanduser("~"))

    def action_hidden(self) -> None:
        self.hidden = not self.hidden
        self._fill()


class RenameScreen(ModalScreen):
    DEFAULT_CSS = """
    RenameScreen { align: center middle; }
    RenameScreen > Vertical { width: 34; height: auto; border: round cyan; padding: 1; background: $surface; }
    """
    BINDINGS = [Binding("escape", "dismiss(None)", "취소")]

    def __init__(self, cur: str) -> None:
        super().__init__()
        self.cur = cur

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("새 이름")
            yield Input(value=self.cur)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() or None)


class ConfirmScreen(ModalScreen):
    DEFAULT_CSS = """
    ConfirmScreen { align: center middle; }
    ConfirmScreen > Vertical { width: 34; height: auto; border: round red; padding: 1; background: $surface; }
    """
    BINDINGS = [Binding("y,ㅛ", "dismiss(True)", "예"), Binding("n,ㅜ,escape", "dismiss(False)", "아니오")]

    def __init__(self, msg: str, yes: str = "종료") -> None:
        super().__init__()
        self.msg = msg
        self.yes = yes

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(self.msg)
            yield Label(f"y: {self.yes}   n / esc: 취소", classes="dim")


class HubApp(App):
    CSS = """
    Screen { background: ansi_default; }  /* terminal default bg: tmux window-style dims it when inactive */
    #title { background: $success-darken-1; color: $text; padding: 0 1; text-style: bold; }
    #title.idle { background: $surface-lighten-1; color: $text-muted; text-style: none; }
    #usage { height: auto; padding: 0 1; border-top: solid $primary-darken-2; }
    #hint { dock: bottom; height: 8; color: $text-muted; padding: 0 1; }
    """

    def compose(self) -> ComposeResult:
        yield Static(" ● Agent Hub · 키 입력 가능", id="title")
        with VerticalScroll(id="scroll"):
            yield SessionList()
        yield UsagePanel()
        yield Static("o 전체 현황(F4) · a 어드민(AI)\nt 타임라인(F3) · v 라이브(F5)\nu 사용 현황(F6)\nn 새로 · ⏎/더블클릭 열기\nx 세션 닫기 · r 이름\nq 나가기 · Q 허브 종료 · F2 복귀\n(한글 모드에서도 동작)", id="hint")

    def on_mount(self) -> None:
        lst = self.query_one(SessionList)
        self.query_one("#scroll", VerticalScroll).can_focus = False
        lst.focus()
        lst.reload()
        self.run_worker(core.refresh_profiles, thread=True)
        usage = self.query_one(UsagePanel)
        usage.load()
        self.set_interval(20.0, usage.load)
        lst.load_past()
        self.set_interval(1.0, lst.reload)
        self.set_interval(30.0, lst.load_past)


def run() -> None:
    HubApp().run()
