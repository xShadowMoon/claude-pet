"""验证第 4 阶段：上下文占用、缓存倒计时、tok/s、状态文件兜底、额度走势和本周预测。"""

import json
import os
import tempfile
import time
import unittest
from unittest import mock

from petapp import cc_status, common, usage
from petapp.sessions import Session, SessionTracker


class ContextTests(unittest.TestCase):
    def test_window_sizes(self):
        self.assertEqual(usage.context_window("claude-opus-5-5"), 1_000_000)
        self.assertEqual(usage.context_window("claude-sonnet-4-5[1m]"), 1_000_000)
        self.assertEqual(usage.context_window("claude-sonnet-4-5"), 200_000)

    def test_cache_ttl(self):
        self.assertEqual(usage.cache_ttl({"cache_creation": {"ephemeral_1h_input_tokens": 5}}), 3600)
        self.assertEqual(usage.cache_ttl({"cache_creation": {"ephemeral_5m_input_tokens": 5,
                                                             "ephemeral_1h_input_tokens": 5}}), 300)
        self.assertEqual(usage.cache_ttl({}), 300)


class ScannerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = common.DATA_DIR
        common.DATA_DIR = os.path.join(self.tmp.name, "data")

    def tearDown(self):
        common.DATA_DIR = self._old
        self.tmp.cleanup()

    def test_context_follows_latest_main_reply(self):
        root = os.path.join(self.tmp.name, "p")
        os.makedirs(root)
        rows = [
            {"type": "assistant", "sessionId": "s1", "timestamp": "2026-11-28T01:00:00Z",
             "message": {"id": "a", "model": "claude-sonnet-4-5",
                         "usage": {"input_tokens": 1000, "output_tokens": 50, "cache_read_input_tokens": 99000,
                                   "cache_creation": {"ephemeral_1h_input_tokens": 0}}}},
            {"type": "assistant", "sessionId": "s1", "isSidechain": True, "timestamp": "2026-11-28T01:01:00Z",
             "message": {"id": "b", "model": "claude-sonnet-4-5", "usage": {"input_tokens": 5, "output_tokens": 5}}},
        ]
        with open(os.path.join(root, "s1.jsonl"), "w", encoding="utf-8") as fh:
            for o in rows:
                fh.write(json.dumps(o, separators=(",", ":")) + "\n")
        sc = usage.TranscriptScanner()
        sc.roots = [root]
        sc.scan_all()
        self.assertEqual(sc.ctx["s1"]["tok"], 100_000)
        self.assertEqual(sc.ctx["s1"]["win"], 200_000)
        self.assertEqual(sc.out_tok["s1"], 55)


class TurnExtrasTests(unittest.TestCase):
    def test_apply(self):
        from petapp.window import apply_turn_extras
        s = Session("s1")
        apply_turn_extras(s, {"ctx": {"tok": 50_000, "win": 200_000, "ts": 1000.0, "ttl": 300},
                              "out": 400, "seconds": 20})
        self.assertAlmostEqual(s.context_pct, 25.0)
        self.assertEqual(s.cache_until, 1300.0)
        self.assertAlmostEqual(s.tok_rate, 20.0)
        s.context_pct, s.context_from_bar = 70.0, True
        apply_turn_extras(s, {"ctx": {"tok": 1, "win": 200_000}})
        self.assertEqual(s.context_pct, 70.0)          # 状态栏的数字更准，不覆盖

    def test_cache_countdown_in_facts(self):
        s = Session("s1")
        s.cache_until = time.time() + 125
        self.assertIn("缓存还热 2:0", s.facts())
        s.cache_until = time.time() - 30
        self.assertIn("缓存凉了", s.facts())
        s.cache_until = time.time() - 3600
        self.assertNotIn("缓存", s.facts())


class StatusFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, pid, data):
        with open(os.path.join(self.tmp.name, f"{pid}.json"), "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def test_read_skips_desktop_and_junk(self):
        self.put(1, {"sessionId": "s1", "status": "waiting", "cwd": "/x"})
        self.put(2, {"sessionId": "s2", "status": "waiting", "entrypoint": "claude-desktop"})
        self.put(3, {"sessionId": "s3", "status": "weird"})
        with open(os.path.join(self.tmp.name, "4.json"), "w") as fh:
            fh.write("{bad")
        out = cc_status.read_statuses(self.tmp.name)
        self.assertEqual(list(out), ["s1"])
        self.assertEqual(out["s1"]["pid"], "1")

    def test_old_files_ignored(self):
        self.put(1, {"sessionId": "s1", "status": "waiting"})
        self.assertEqual(cc_status.read_statuses(self.tmp.name, now=time.time() + 7 * 3600), {})

    def test_apply_marks_and_clears_waiting(self):
        tr = SessionTracker()
        s = tr.sessions["s1"] = Session("s1")
        s.state = "working"
        s.last_event_at = time.time() - 10
        self.assertTrue(cc_status.apply_statuses(tr, {"s1": {"status": "waiting"}}))
        self.assertEqual(s.state, "waiting")
        self.assertTrue(s.file_waiting)
        self.assertTrue(cc_status.apply_statuses(tr, {"s1": {"status": "busy"}}))
        self.assertEqual(s.state, "working")
        self.assertFalse(s.file_waiting)

    def test_apply_leaves_pending_approvals_alone(self):
        tr = SessionTracker()
        s = tr.sessions["s1"] = Session("s1")
        s.state = "working"
        s.last_event_at = time.time() - 10
        self.assertFalse(cc_status.apply_statuses(tr, {"s1": {"status": "waiting"}}, pending_sids={"s1"}))
        self.assertEqual(s.state, "working")

    def test_hook_waiting_not_cleared_by_file(self):
        tr = SessionTracker()
        s = tr.sessions["s1"] = Session("s1")
        s.state = "waiting"                                # hook 说的，不是文件补的
        cc_status.apply_statuses(tr, {"s1": {"status": "busy"}})
        self.assertEqual(s.state, "waiting")


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "h.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_daily_peaks_and_reload(self):
        h = usage.QuotaHistory(self.path)
        now = time.time()
        h.add(now - 86400, 30, 10, 999)
        h.add(now - 3600, 50, 20, 999)
        h.add(now - 600, 10, 25, 999)
        again = usage.QuotaHistory(self.path)
        days = again.daily(3)
        self.assertEqual(days[-1][2], 25)
        self.assertEqual(days[-1][1], 50)
        self.assertEqual(len(days), 3)

    def test_close_samples_merge(self):
        h = usage.QuotaHistory(self.path)
        h.add(1000, 1, 5, 0)
        h.add(1060, 2, 5, 0)
        self.assertEqual(len(h.points), 1)

    def test_predict_week(self):
        h = usage.QuotaHistory(self.path)
        now = time.time()
        reset = now + 3 * 86400
        h.add(now - 7200, 0, 40, reset)
        h.add(now, 0, 50, reset)          # 两小时涨 10%
        eta = h.predict_week(50, reset, now)
        self.assertAlmostEqual(eta, 10 * 3600, delta=1)
        self.assertIsNone(h.predict_week(50, reset + 86400 * 7, now))     # 换了一周不算


if __name__ == "__main__":
    unittest.main()
