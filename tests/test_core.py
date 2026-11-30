import time
import unittest
from unittest import mock

from hub import core, fx
from hub.sidebar import short_model, short_path


class Formatting(unittest.TestCase):
    def test_fmt_tok(self):
        self.assertEqual(core.fmt_tok(999), "999")
        self.assertEqual(core.fmt_tok(1500), "1.5k")
        self.assertEqual(core.fmt_tok(2_340_000), "2.3M")

    def test_fmt_dur(self):
        self.assertEqual(core.fmt_dur(59), "0m")
        self.assertEqual(core.fmt_dur(125), "2m")
        self.assertEqual(core.fmt_dur(3 * 3600 + 5 * 60), "3h05m")

    def test_short_path_truncates_from_the_left(self):
        p = short_path("/a/very/long/path/that/does/not/fit/project", 12)
        self.assertEqual(len(p), 12)
        self.assertTrue(p.startswith("…") and p.endswith("project"))

    def test_short_model(self):
        self.assertEqual(short_model("claude-opus-5-5"), "opus-5-5")
        self.assertEqual(short_model("gpt-x"), "gpt-x")


class Args(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(core.parse_args("--chrome --model claude-opus-5-5 --foo bar"),
                         (True, "claude-opus-5-5", "--foo bar"))
        self.assertEqual(core.parse_args("--model=x"), (False, "x", ""))
        self.assertEqual(core.parse_args("-m y --z"), (False, "y", "--z"))

    def test_parse_unbalanced_quote_is_left_alone(self):
        self.assertEqual(core.parse_args("--foo 'bar"), (False, "", "--foo 'bar"))

    def test_join(self):
        self.assertEqual(core.join_args("claude", True, "m1", "--x"), "--chrome --model m1 --x")
        self.assertEqual(core.join_args("codex", True, "m1", ""), "-m m1")  # --chrome is claude-only

    def test_round_trip(self):
        chrome, model, rest = core.parse_args(core.join_args("claude", True, "m1", "--x 1"))
        self.assertEqual((chrome, model, rest), (True, "m1", "--x 1"))


class Timeline(unittest.TestCase):
    def rows(self, events, hours=1.0, buckets=6):
        with mock.patch.object(core, "_tl_events", return_value=events):
            return core.timeline(hours, buckets)[2]

    def test_buckets_and_totals(self):
        now = time.time()
        r = self.rows([{"id": "a", "name": "A", "state": "working", "t": now - 3600},
                       {"id": "a", "name": "A", "state": "idle", "t": now - 1800}])
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["cells"], ["working"] * 3 + ["idle"] * 3)
        self.assertAlmostEqual(r[0]["secs"]["working"], 1800, delta=5)
        self.assertAlmostEqual(r[0]["secs"]["idle"], 1800, delta=5)

    def test_short_wait_wins_its_bucket(self):
        now = time.time()  # 3 of 10 minutes waiting: >= 20% of the bucket
        r = self.rows([{"id": "a", "name": "A", "state": "working", "t": now - 600},
                       {"id": "a", "name": "A", "state": "waiting", "t": now - 180}])
        self.assertEqual(r[0]["cells"][-1], "waiting")

    def test_gone_session_leaves_empty_cells(self):
        now = time.time()
        r = self.rows([{"id": "a", "name": "A", "state": "working", "t": now - 3600},
                       {"id": "a", "name": "A", "state": "gone", "t": now - 1800}])
        self.assertEqual(r[0]["cells"], ["working"] * 3 + [None] * 3)

    def test_session_entirely_before_the_window_is_dropped(self):
        now = time.time()
        r = self.rows([{"id": "a", "name": "A", "state": "working", "t": now - 9000},
                       {"id": "a", "name": "A", "state": "gone", "t": now - 7200}])
        self.assertEqual(r, [])


class Fx(unittest.TestCase):
    def test_meaningful_drops_borders_and_blanks(self):
        text = "╭────╮\n│ hi │\n\n  > \nreal output  \n────"
        self.assertEqual(fx.meaningful(text), ["│ hi │", "real output"])

    def test_popups_all_have_a_key(self):
        self.assertEqual(sorted(k for k, _, _ in core.POPUPS.values()), ["F3", "F4", "F5", "F6"])
        for view in core.POPUPS:
            self.assertIn(f"-m hub {view}", core.TMUX_CONF)


if __name__ == "__main__":
    unittest.main()
