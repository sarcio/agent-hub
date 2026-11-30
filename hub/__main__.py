"""CLI: agent-hub [attach] | new [프로필] [dir] [-- 추가옵션...] | profiles | stop
어드민/자동화용: list | tail <세션> [줄수] | send <세션> <텍스트> | spawn [--profile P] [--name N] [--cwd D] [-- 옵션]
               | history [시간] | timeline(팝업) | close <세션> | rename <세션> <이름> | show <세션> | admin-profile [프로필]"""
import os
import shlex
import sys

from . import core


def attach() -> None:
    core.ensure_hub(restart_sidebar=True)
    env = dict(os.environ)
    env.pop("TMUX", None)
    os.execvpe("tmux", ["tmux", "-L", core.SOCKET, "-f", str(core.CONF), "attach-session", "-t", core.HUB], env)


def admin_cli(cmd: str, a: list[str]) -> None:
    if cmd == "admin-profile":
        if a:
            core.set_admin_profile(a[0])
        print(f"어드민 기본 LLM 프로필: {core.admin_profile()}")
        return
    core.ensure_hub()
    if cmd == "list":
        alive = core.panes()
        for s in core.load_sessions():
            u = core.usage_of(s)
            st = core.status_of(s, alive.get(s.pane_id, False))
            print(f"{s.id}  {s.name}  [{s.profile or s.llm}]  {st}{'  (admin)' if s.role == 'admin' else ''}"
                  f"  {s.cwd}  {core.fmt_tok(u.total)} tok")
    elif cmd == "history":  # text timeline for the admin agent: history [hours=6]
        hours = float(a[0]) if a else 6.0
        _, _, rows = core.timeline(hours, 24)
        sym = {"working": "W", "waiting": "!", "idle": "-", "exited": "x", None: "."}
        print(f"최근 {hours:g}시간 (W=작업 !=입력대기 -=유휴 x=종료 .=없음, 오른쪽이 현재)")
        for r in rows:
            sec = r["secs"]
            print(f"{r['id']}  {r['name'][:16]:16} {''.join(sym.get(c, '?') for c in r['cells'])}  "
                  f"작업 {core.fmt_dur(sec.get('working', 0))} 대기 {core.fmt_dur(sec.get('waiting', 0))}")
    elif cmd == "tail":
        print(core.tail_text(core.find_session(a[0]), int(a[1]) if len(a) > 1 else 40))
    elif cmd == "send":
        if len(a) < 2:
            raise ValueError("사용법: send <세션> <텍스트>")
        s = core.find_session(a[0])
        core.send_text(s, " ".join(a[1:]))
        print(f"전송됨 → {s.name}")
    elif cmd == "spawn":
        extra = ""
        if "--" in a:
            i = a.index("--")
            extra = " ".join(shlex.quote(x) for x in a[i + 1:])
            a = a[:i]
        opt = {"--profile": "claude", "--name": "", "--cwd": os.getcwd()}
        for k in opt:
            if k in a:
                opt[k] = a[a.index(k) + 1]
        s = core.create_session(opt["--name"], opt["--profile"], opt["--cwd"], extra)
        print(f"세션 생성: {s.id} {s.name} ({s.profile}) @ {s.cwd}")
    elif cmd == "close":
        s = core.find_session(a[0])
        if s.role == "admin":
            raise ValueError("어드민은 닫을 수 없습니다")
        core.kill_session(s)
        print(f"닫음: {s.name}")
    elif cmd == "rename":
        s = core.find_session(a[0])
        core.rename_session(s.id, " ".join(a[1:]))
        print("이름 변경됨")
    elif cmd == "show":
        core.show(core.find_session(a[0]).pane_id, focus=False)


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "attach"
    if cmd == "sidebar":
        from .sidebar import run
        run()
    elif cmd == "timeline":
        from .timeline import run
        run()
    elif cmd == "usage":
        from .usage import run
        run()
    elif cmd == "live":
        from .live import run
        run()
    elif cmd == "overview":
        from .overview import run
        run()
    elif cmd == "attach":
        attach()
    elif cmd == "new":
        # agent-hub new [claude|codex] [dir]  -> uses current dir by default
        args = sys.argv[2:]
        extra = ""
        if "--" in args:
            i = args.index("--")
            extra = " ".join(shlex.quote(a) for a in args[i + 1:])
            args = args[:i]
        names = [p.name for p in core.load_profiles()]
        llm = args.pop(0) if args and args[0] in names else "claude"
        cwd = args[0] if args else os.getcwd()
        core.ensure_hub()
        s = core.create_session("", llm, cwd, extra)
        core.show(s.pane_id, focus=False)
        print(f"세션 생성: {s.name} ({llm}) @ {s.cwd}")
        attach()
    elif cmd == "profiles":
        core.refresh_profiles()
        for pr in core.load_profiles():
            env = " ".join(f"{k}={v}" for k, v in (pr.env or {}).items())
            print(f"{pr.name:12} {pr.llm:7} {env} {pr.bin} {pr.args}".rstrip())
    elif cmd in ("list", "tail", "send", "spawn", "close", "rename", "show", "admin-profile", "history"):
        try:
            admin_cli(cmd, sys.argv[2:])
        except (ValueError, RuntimeError) as e:
            print(f"오류: {e}", file=sys.stderr)
            sys.exit(1)
    elif cmd == "stop":
        core.tmux("kill-server")
        print("허브 서버 종료")
    else:
        print(__doc__)


main()
