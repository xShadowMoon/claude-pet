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

    START = 1764200000.0

    def probe(self, pid):
        return {1: self.START, 2: self.START, 3: self.START, 5: self.START + 600}.get(pid)

    def real(self, pid, sid, status="waiting", **extra):
        data = {"pid": pid, "procStart": int(self.START * 1000), "sessionId": sid, "status": status,
                "entrypoint": "cli", "cwd": "/x", "kind": "interactive",
                "updatedAt": int(time.time() * 1000), "statusUpdatedAt": int(time.time() * 1000)}
        data.update(extra)
        self.put(pid, data)

    def test_read_skips_desktop_and_junk(self):
        self.real(1, "s1")
        self.real(2, "s2", entrypoint="claude-desktop")
        self.real(3, "s3", status="weird")
        with open(os.path.join(self.tmp.name, "4.json"), "w") as fh:
            fh.write("{bad")
        out = cc_status.read_statuses(self.tmp.name, probe=self.probe)
        self.assertEqual(list(out), ["s1"])
        self.assertEqual(out["s1"]["pid"], "1")

    def test_dead_or_reused_pid_not_trusted(self):
        self.real(1, "alive")
        self.real(9, "dead")                                   # 进程已经没了
        self.real(5, "reused")                                 # 进程号被别的程序占了，启动时间对不上
        self.real(3, "nostart", procStart=None)                # 没有 procStart
        self.real(2, "junkstart", procStart="昨天")            # procStart 看不懂
        out = cc_status.read_statuses(self.tmp.name, probe=self.probe)
        self.assertEqual(list(out), ["alive"])

    def test_proc_start_formats(self):
        t = self.START
        for v in (t, t * 1000, str(int(t * 1000)), (t + 11644473600) * 1e7,
                  "2025-11-26T23:33:20+00:00"):
            self.assertAlmostEqual(cc_status.proc_start_seconds(v), t, delta=1, msg=repr(v))
        for v in (None, True, "", "abc", 12345):
            self.assertIsNone(cc_status.proc_start_seconds(v))

    def test_real_process_check(self):
        import psutil
        me = psutil.Process(os.getpid())
        self.assertTrue(cc_status.process_matches(os.getpid(), me.create_time() * 1000))
        self.assertFalse(cc_status.process_matches(os.getpid(), (me.create_time() - 3600) * 1000))

    def test_old_files_ignored(self):
        self.real(1, "s1")
        self.assertEqual(cc_status.read_statuses(self.tmp.name, now=time.time() + 7 * 3600, probe=self.probe), {})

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
        import datetime
        h = usage.QuotaHistory(self.path)
        noon = datetime.datetime.combine(datetime.date.today(), datetime.time(12, 0)).timestamp()
        h.add(noon - 86400, 30, 10, 999)
        h.add(noon - 3600, 50, 20, 999)
        h.add(noon - 600, 10, 25, 999)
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
