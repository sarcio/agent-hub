import json
import multiprocessing
import os
import tempfile
import time
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest import mock

from hub import core, stats


def session(sid, **kw):
    base = dict(id=sid, name=sid, llm="claude", cwd="/work/demo", created=time.time(), pane_id=f"%{sid}")
    return core.Session(**{**base, **kw})


def _add_many(tag):
    for i in range(25):
        with core.store() as data:
            cur = data.get("sessions", [])
            time.sleep(0.001)  # widen the read-modify-write window
            data["sessions"] = cur + [asdict(session(f"{tag}{i}"))]


class Store(unittest.TestCase):
    def setUp(self):
        core.STORE.unlink(missing_ok=True)

    def test_concurrent_writers_lose_nothing(self):
        ctx = multiprocessing.get_context("fork")
        procs = [ctx.Process(target=_add_many, args=(t,)) for t in "abcd"]
        for p in procs:
            p.start()
        for p in procs:
            p.join()
        self.assertEqual(len(core.load_sessions()), 100)
        self.assertEqual(list(core.HOME.glob("*.tmp")), [])

    def test_failed_update_is_not_saved(self):
        with core.store() as data:
            data["sessions"] = [asdict(session("keep"))]
        with self.assertRaises(RuntimeError):
            with core.store() as data:
                data["sessions"] = []
                raise RuntimeError
        self.assertEqual([s.id for s in core.load_sessions()], ["keep"])

    def test_rename_and_retire(self):
        with core.store() as data:
            data["sessions"] = [asdict(session("a", claude_uuid="u1")), asdict(session("b", claude_uuid="u2"))]
        core.rename_session("b", "새 이름")
        core._retire([core.load_sessions()[0]])
        self.assertEqual([(s.id, s.name) for s in core.load_sessions()], [("b", "새 이름")])
        self.assertEqual([h.id for h in core.load_history()], ["a"])


def rollout(root: Path, name: str, cwd: str, started: float, mtime: float) -> Path:
    d = root / "sessions" / "2026" / "01" / "01"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"rollout-{name}.jsonl"
    iso = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(started))
    p.write_text(json.dumps({"type": "session_meta", "payload": {"id": name, "cwd": cwd, "timestamp": iso}}) + "\n")
    os.utime(p, (mtime, mtime))
    return p


class CodexFile(unittest.TestCase):
    def setUp(self):
        core.STORE.unlink(missing_ok=True)
        self.home = Path(tempfile.mkdtemp())

    def test_older_conversation_with_new_messages_is_not_picked(self):
        now = time.time()
        rollout(self.home, "old", "/work/demo", now - 3600, now + 5)   # started earlier, still being used
        new = rollout(self.home, "new", "/work/demo", now + 2, now + 3)
        rollout(self.home, "other", "/work/else", now + 1, now + 3)
        s = session("x", llm="codex", created=now, config_dir=str(self.home))
        self.assertEqual(core._find_codex_file(s), str(new))

    def test_nothing_started_yet(self):
        now = time.time()
        rollout(self.home, "old", "/work/demo", now - 3600, now + 5)
        s = session("x", llm="codex", created=now, config_dir=str(self.home))
        self.assertEqual(core._find_codex_file(s), "")

    def test_profile_codex_home_is_scanned_for_usage_history(self):
        pr = core.Profile("cx2", "codex", "codex", {"CODEX_HOME": str(self.home)})
        with mock.patch.object(core, "load_profiles", return_value=[pr]):
            self.assertIn(Path(os.path.realpath(self.home)), stats._roots("codex"))
            self.assertNotIn(Path(os.path.realpath(self.home)), stats._roots("claude"))


class Limits(unittest.TestCase):
    def test_alias_of_the_same_account_supplies_the_numbers(self):
        cfg = tempfile.mkdtemp()
        prs = [core.Profile("claude", "claude", "claude", {"CLAUDE_CONFIG_DIR": cfg}),
               core.Profile("work", "claude", "claude", {"CLAUDE_CONFIG_DIR": cfg}),
               core.Profile("solo", "claude", "claude", {"CLAUDE_CONFIG_DIR": tempfile.mkdtemp()})]
        d = core.HOME / "usage"
        d.mkdir(parents=True, exist_ok=True)
        (d / "work.json").write_text(json.dumps(
            {"ts": 123.0, "windows": {"five_hour": {"pct": 42, "resets_at": 999}}}))
        try:
            with mock.patch.object(core, "load_profiles", return_value=prs):
                lims = core.usage_limits()
        finally:
            (d / "work.json").unlink()
        self.assertEqual([x.name for x in lims], ["claude", "solo"])
        self.assertEqual(lims[0].windows, [("5h", 42, 999)])
        self.assertEqual(lims[0].ts, 123.0)


if __name__ == "__main__":
    unittest.main()
