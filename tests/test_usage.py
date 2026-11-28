# -*- coding: utf-8 -*-
"""验证 Claude 额度的过期处理、别处用量估算和多台电脑的记录合并。"""

import json
import os
import tempfile
import time
import unittest
from unittest import mock

from petapp import usage


def line(mid, sid, ts, out=1000, model="claude-opus-5-5"):
    return json.dumps({"type": "assistant", "sessionId": sid, "timestamp": ts, "cwd": "D:\\proj",
                       "message": {"id": mid, "model": model,
                                   "usage": {"input_tokens": 10, "output_tokens": out}}},
                      separators=(",", ":")) + "\n"


class UsageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = os.path.join(self.tmp.name, "data")
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(os.path.join(self.home, "projects", "p"))
        for target in ("petapp.usage.data_path", "petapp.common.data_path"):
            p = mock.patch(target, lambda name: (os.makedirs(self.data, exist_ok=True),
                                                 os.path.join(self.data, name))[1])
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch("petapp.usage.claude_home", lambda: self.home)
        p.start()
        self.addCleanup(p.stop)

    def hub(self, used=40.0, age=0.0, reset_in=3600.0):
        hub = usage.UsageHub(fetch_quota=False)
        now = time.time()
        hub.quota = {"fetched_at": now - age, "windows": [
            {"key": "five_hour", "label": "5 小时", "used": used, "resets_at": now + reset_in}]}
        return hub

    def test_stale_quota_is_not_shown_as_current(self):
        hub = self.hub(age=5 * 86400)
        hub.quota_error = "命令行版 Claude Code 没登录，拿不到额度。"
        self.assertIsNone(hub.window("five_hour"))
        self.assertEqual(hub.windows(), [])
        self.assertEqual(hub.hud_note(), "需要登录")
        self.assertIn("旧数字不显示", hub.stale_note())
        self.assertFalse(hub.cli_summary()["fresh"])

    def test_fresh_quota_is_shown(self):
        hub = self.hub(age=60)
        self.assertEqual(hub.window("five_hour")["used"], 40.0)
        self.assertEqual(hub.stale_note(), "")

    def test_missing_token_reports_login(self):
        with open(os.path.join(self.home, ".credentials.json"), "w", encoding="utf-8") as fh:
            json.dump({"claudeAiOauth": {"accessToken": "", "expiresAt": 0}}, fh)
        with self.assertRaises(usage.QuotaError) as ctx:
            usage.fetch_quota()
        self.assertEqual(ctx.exception.kind, "none")
        self.assertIn("claude auth login", ctx.exception.text)

    def test_other_device_share_uses_best_seen_ratio(self):
        hub = self.hub(used=40.0)
        hub.calib = {"five_hour": {"1": 0.30}}          # 以前量到过 1% ≈ $0.30
        hub.local = {"win": {"five_hour": [1000, 6.0]}}  # 本机这个窗口只花了 $6 ≈ 20%
        self.assertAlmostEqual(hub.cost_per_percent(), 0.30)
        local, other = hub.other_share("five_hour")
        self.assertAlmostEqual(local, 20.0)
        self.assertAlmostEqual(other, 20.0)
        hub.local = {"win": {"five_hour": [1000, 11.7]}}  # 基本都是本机用的，就不提别处
        self.assertIsNone(hub.other_share("five_hour"))

    def test_learn_keeps_highest_ratio_per_window(self):
        hub = self.hub(used=20.0)
        hub.local = {"win": {"five_hour": [1000, 5.0]}}
        hub._learn()
        hub.local = {"win": {"five_hour": [1000, 3.0]}}   # 别处用多了，比值变低，不该覆盖
        hub._learn()
        self.assertEqual(list(hub.calib["five_hour"].values()), [0.25])

    def test_extra_root_is_merged_and_split_by_device(self):
        other = os.path.join(self.tmp.name, "other", "projects", "q")
        os.makedirs(other)
        ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        with open(os.path.join(self.home, "projects", "p", "a.jsonl"), "w", encoding="utf-8") as fh:
            fh.write(line("m1", "s1", ts) + line("m2", "s1", ts))
        with open(os.path.join(other, "b.jsonl"), "w", encoding="utf-8") as fh:
            fh.write(line("m3", "s2", ts) + line("m1", "s1", ts))      # m1 是重复的，不能算两次
        usage.save_extra_roots([("笔记本", os.path.dirname(other))])
        scanner = usage.TranscriptScanner()
        self.assertEqual(scanner.extra_roots, [("笔记本", os.path.dirname(other))])
        scanner.scan_all()
        today = scanner.summary(1)
        self.assertEqual(today["msgs"], 3)
        devices = {name: tokens for name, _cost, tokens in today["devices"]}
        self.assertEqual(devices, {usage.LOCAL_DEVICE: 2020, "笔记本": 1010})


if __name__ == "__main__":
    unittest.main()
