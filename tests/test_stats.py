import json
import tempfile
import time
import unittest
from pathlib import Path

from hub import prices, stats


def ts(hour=10):
    """An ISO timestamp for today at the given local hour (as the transcripts store it, in UTC)."""
    t = time.mktime(time.localtime()[:3] + (hour, 0, 0, 0, 0, -1))
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))


def write(lines) -> Path:
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
    f.write("\n".join(json.dumps(x) for x in lines))
    f.close()
    return Path(f.name)


def claude_msg(mid, model, usage, hour=10, cwd="/work/demo"):
    return {"type": "assistant", "timestamp": ts(hour), "cwd": cwd, "uuid": mid,
            "message": {"id": mid, "model": model, "usage": usage}}


class ClaudeScan(unittest.TestCase):
    def test_counts_and_cache_breakdown(self):
        p = write([
            claude_msg("m1", "claude-opus-5-5", {
                "input_tokens": 100, "output_tokens": 50, "cache_creation_input_tokens": 30,
                "cache_read_input_tokens": 1000,
                "cache_creation": {"ephemeral_5m_input_tokens": 10, "ephemeral_1h_input_tokens": 20}}),
        ])
        r = stats._scan_claude(p)
        self.assertEqual(r["proj"], "demo")
        (key, by), = r["acc"].items()
        self.assertTrue(key.endswith("|10"))
        self.assertEqual(by["claude-opus-5-5"], [180, 100, 50, 10, 20, 1000])

    def test_same_message_id_is_counted_once_keeping_the_latest(self):
        u1 = {"input_tokens": 10, "output_tokens": 1}
        u2 = {"input_tokens": 10, "output_tokens": 40}
        p = write([claude_msg("m1", "claude-sonnet-5-5", u1), claude_msg("m1", "claude-sonnet-5-5", u2)])
        vec = next(iter(stats._scan_claude(p)["acc"].values()))["claude-sonnet-5-5"]
        self.assertEqual(vec[:3], [50, 10, 40])

    def test_cache_write_without_breakdown_is_priced_as_5_minute(self):
        p = write([claude_msg("m1", "claude-sonnet-5-5",
                              {"input_tokens": 1, "output_tokens": 1, "cache_creation_input_tokens": 8})])
        vec = next(iter(stats._scan_claude(p)["acc"].values()))["claude-sonnet-5-5"]
        self.assertEqual(vec[3:5], [8, 0])

    def test_synthetic_and_non_assistant_lines_are_ignored(self):
        p = write([
            claude_msg("m1", "<synthetic>", {"input_tokens": 5, "output_tokens": 5}),
            {"type": "user", "timestamp": ts(), "message": {"usage": {"input_tokens": 9}}},
            "not even a dict with usage",
        ])
        self.assertEqual(stats._scan_claude(p)["acc"], {})


class CodexScan(unittest.TestCase):
    def tok(self, total, inp, cached, out, hour=9):
        return {"timestamp": ts(hour), "type": "event_msg", "payload": {"type": "token_count", "info": {
            "total_token_usage": {"total_tokens": total, "input_tokens": inp, "cached_input_tokens": cached,
                                  "output_tokens": out}}}}

    def test_cumulative_counters_become_deltas_per_model(self):
        p = write([
            {"type": "turn_context", "payload": {"model": "gpt-a", "cwd": "/work/cx"}},
            self.tok(100, 80, 30, 20),
            self.tok(100, 80, 30, 20),          # repeated snapshot: no new usage
            {"type": "turn_context", "payload": {"model": "gpt-b"}},
            self.tok(160, 120, 30, 40),
        ])
        r = stats._scan_codex(p)
        self.assertEqual(r["proj"], "cx")
        by = next(iter(r["acc"].values()))
        self.assertEqual(by["gpt-a"], [100, 50, 20, 0, 0, 30])   # input minus the cached part
        self.assertEqual(by["gpt-b"], [60, 40, 20, 0, 0, 0])


class Prices(unittest.TestCase):
    def setUp(self):
        self.table = prices.load()

    def test_longest_prefix_wins(self):
        self.assertEqual(prices.lookup("claude-opus-5-5", self.table)["in"], 4.0)
        self.assertEqual(prices.lookup("claude-opus-5", self.table)["in"], 5.0)
        self.assertEqual(prices.lookup("claude-opus-5-5[1m]", self.table)["in"], 4.0)
        self.assertIsNone(prices.lookup("gpt-unknown", self.table))

    def test_cost_formula(self):
        # sonnet 5.5: $2 in, $10 out, cache read 0.05x, writes 1.25x / 2x
        usd = prices.cost("claude-sonnet-5-5", 1_000_000, 1_000_000, 1_000_000, 1_000_000, 1_000_000, self.table)
        self.assertAlmostEqual(usd, 2 + 10 + 2.5 + 4 + 0.1)
        self.assertIsNone(prices.cost("gpt-unknown", 1, 1, 0, 0, 0, self.table))

    def test_user_file_adds_and_overrides(self):
        prices.FILE.parent.mkdir(parents=True, exist_ok=True)
        prices.FILE.write_text(json.dumps({"gpt-x": {"in": 1, "out": 2, "cache_read": 0.5}}))
        try:
            t = prices.load()
            self.assertAlmostEqual(prices.cost("gpt-x-mini", 1_000_000, 1_000_000, 0, 0, 2_000_000, t), 4.0)
        finally:
            prices.FILE.unlink()

    def test_fmt(self):
        self.assertEqual(prices.fmt(3.456), "$3.46")
        self.assertEqual(prices.fmt(1234.5), "$1,234")


class Aggregate(unittest.TestCase):
    def test_days_cost_hours_projects(self):
        today = time.strftime("%Y-%m-%d")
        files = [{"proj": "demo", "acc": {f"{today}|10": {"claude-sonnet-5-5": [300, 100, 200, 0, 0, 0],
                                                         "gpt-unknown": [50, 25, 25, 0, 0, 0]}}},
                 {"proj": "old", "acc": {"2020-01-01|03": {"claude-sonnet-5-5": [7, 7, 0, 0, 0, 0]}}}]
        d = stats.aggregate(files, prices.load())
        self.assertEqual(d["days"][today], {"claude-sonnet-5-5": 300, "gpt-unknown": 50})
        self.assertEqual(d["hours"][10], 350)
        self.assertEqual(d["proj"], {"demo": 350})                 # the 2020 file is outside the 7 days
        self.assertAlmostEqual(d["cost_days"][today], (100 * 2 + 200 * 10) / 1e6)
        self.assertIsNone(d["cost_model"]["gpt-unknown"])          # unknown price: reported, not guessed
        self.assertEqual(d["files"], 2)
        # older use in a still-active file stays out of every figure, cost included
        self.assertNotIn("2020-01-01", d["days"])
        self.assertAlmostEqual(d["cost_model"]["claude-sonnet-5-5"], (100 * 2 + 200 * 10) / 1e6)


if __name__ == "__main__":
    unittest.main()
