"""验证第 3 阶段的统计：桌面版记录、标题优先级、永久汇总、未计价、本月 / 全部、热力图、价格表。"""

import datetime
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from petapp import common, usage


def line(mid, ts, model="claude-sonnet-4-5", sid="s1", cwd="D:\\code\\demo", inp=100, out=20, cr=0, cw=0):
    return {"type": "assistant", "sessionId": sid, "cwd": cwd, "timestamp": ts,
            "message": {"id": mid, "model": model,
                        "usage": {"input_tokens": inp, "output_tokens": out,
                                  "cache_read_input_tokens": cr, "cache_creation_input_tokens": cw}}}


def iso(day, hour=10):
    return datetime.datetime(day.year, day.month, day.day, hour).astimezone().isoformat()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = common.DATA_DIR
        common.DATA_DIR = os.path.join(self.tmp.name, "data")
        self.home = os.path.join(self.tmp.name, "home")
        self.env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": os.path.join(self.home, ".claude")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        common.DATA_DIR = self._old
        self.tmp.cleanup()

    def write(self, folder, name, rows):
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "a", encoding="utf-8") as fh:
            for o in rows:
                fh.write(json.dumps(o, separators=(",", ":"), ensure_ascii=False) + "\n")
        return path

    def scanner(self, roots):
        sc = usage.TranscriptScanner()
        sc.roots = roots
        return sc


class DesktopTests(Base):
    def test_desktop_dirs_are_found(self):
        app = os.path.join(self.tmp.name, "Roaming", "Claude")
        code = os.path.join(app, "claude-code-sessions", "acct", "org", "x", ".claude", "projects")
        cowork = os.path.join(app, "local-agent-mode-sessions", "acct", ".claude", "transcripts")
        os.makedirs(code)
        os.makedirs(cowork)
        roots = usage.transcript_roots({"APPDATA": os.path.join(self.tmp.name, "Roaming")})
        self.assertIn(os.path.join(self.home, ".claude", "projects"), roots)
        self.assertIn(code, roots)
        self.assertIn(cowork, roots)

    def test_sidebar_title_is_last_fallback(self):
        app = os.path.join(self.tmp.name, "Roaming", "Claude", "claude-code-sessions", "a", "o")
        os.makedirs(app)
        with open(os.path.join(app, "local_1.json"), "w", encoding="utf-8") as fh:
            json.dump({"cliSessionId": "s9", "title": "侧边栏标题"}, fh)
        titles = usage.desktop_titles({"APPDATA": os.path.join(self.tmp.name, "Roaming")})
        self.assertEqual(titles, {"s9": "侧边栏标题"})
        sc = self.scanner([])
        sc.side_titles = titles
        sc.places["s9"] = "demo"
        self.assertEqual(sc.title_of("s9"), "侧边栏标题")
        sc.ai_titles["s9"] = "自动标题"
        self.assertEqual(sc.title_of("s9"), "自动标题")
        sc.titles["s9"] = "我起的"
        self.assertEqual(sc.title_of("s9"), "我起的")

    def test_same_message_in_cli_and_desktop_counted_once(self):
        today = datetime.date.today()
        a = os.path.join(self.tmp.name, "cli")
        b = os.path.join(self.tmp.name, "desk")
        self.write(a, "s1.jsonl", [line("m1", iso(today))])
        self.write(b, "s1.jsonl", [line("m1", iso(today)), line("m2", iso(today))])
        sc = self.scanner([a, b])
        sc.scan_all()
        self.assertEqual(sc.summary(1)["msgs"], 2)


class TitleTests(Base):
    def test_custom_title_beats_ai_title(self):
        root = os.path.join(self.tmp.name, "p")
        today = datetime.date.today()
        self.write(root, "s1.jsonl", [
            {"type": "custom-title", "sessionId": "s1", "customTitle": "修登录"},
            {"type": "ai-title", "sessionId": "s1", "aiTitle": "Fix login bug"},
            {"type": "ai-title", "sessionId": "s2", "aiTitle": "写周报"},
            line("m1", iso(today)), line("m2", iso(today), sid="s2"),
        ])
        sc = self.scanner([root])
        sc.scan_all()
        self.assertEqual(sc.title_of("s1"), "修登录")
        self.assertEqual(sc.title_of("s2"), "写周报")


class SummaryTests(Base):
    def test_old_days_survive_save_but_lose_session_detail(self):
        sc = self.scanner([])
        old = (datetime.date.today() - datetime.timedelta(days=200)).isoformat()
        sc.days[old] = {"cost": 1.0, "in": 10, "out": 0, "cr": 0, "cw": 0, "msgs": 1, "models": {},
                        "sess": {"s1": [1.0, 10]}, "hours": [0.0] * 24, "htok": [0] * 24}
        sc.save()
        again = usage.TranscriptScanner()
        self.assertIn(old, again.days)
        self.assertEqual(again.days[old]["sess"], {})
        self.assertEqual(again.summary_all()["tokens"], 10)

    def test_projects_unpriced_cache_hit_and_month(self):
        root = os.path.join(self.tmp.name, "p")
        today = datetime.date.today()
        self.write(root, "s1.jsonl", [
            line("m1", iso(today), inp=100, out=0, cr=300),
            line("m2", iso(today), model="brand-new-model", inp=50, out=0),
        ])
        sc = self.scanner([root])
        sc.scan_all()
        r1 = sc.summary(1)
        self.assertEqual(r1["unpriced"], 50)
        self.assertEqual(r1["projects"][0][0], "demo")
        self.assertAlmostEqual(r1["cache_hit"], 300 / 450)
        month = sc.summary_month()
        self.assertEqual(month["tokens"], 450)
        self.assertEqual(len(month["series"]), today.day)
        snap = sc.build_snapshot()
        self.assertIn("rmonth", snap)
        self.assertIn("s1", snap["detail"])
        self.assertEqual(snap["detail"]["s1"]["tokens"], 450)
        names = {row[1]: row for row in snap["prices"]}
        self.assertIsNone(names["brand-new-model"][2])

    def test_streak(self):
        sc = self.scanner([])
        today = datetime.date(2026, 11, 28)
        for back in (0, 1, 2, 5, 6, 7, 8):
            k = (today - datetime.timedelta(days=back)).isoformat()
            sc.days[k] = {"cost": 0.0, "in": 1, "out": 0, "cr": 0, "cw": 0}
        act = sc.activity(today)
        self.assertEqual(act["streak"], 3)
        self.assertEqual(act["best"], 4)
        self.assertEqual(act["active"], 7)
        self.assertEqual(len(act["days"]), 371)

    def test_streak_not_broken_by_empty_today(self):
        sc = self.scanner([])
        today = datetime.date(2026, 11, 28)
        for back in (1, 2):
            k = (today - datetime.timedelta(days=back)).isoformat()
            sc.days[k] = {"cost": 0.0, "in": 1, "out": 0, "cr": 0, "cw": 0}
        self.assertEqual(sc.activity(today)["streak"], 2)


class PriceTests(Base):
    def test_save_override_and_reset(self):
        usage.save_price_override("brand-new-model", [1, 2, 0.1])
        self.assertEqual(usage.load_price_overrides()["brand-new-model"], (1.0, 2.0, 0.1))
        usage.save_price_override("brand-new-model", None)
        self.assertNotIn("brand-new-model", usage.load_price_overrides())

    def test_parse_price_text(self):
        from petapp.panel import parse_price_text
        self.assertEqual(parse_price_text("3 15 0.3"), [3.0, 15.0, 0.3])
        self.assertEqual(parse_price_text("3/15"), [3.0, 15.0, 0.30000000000000004])
        self.assertIsNone(parse_price_text("  "))
        self.assertIs(parse_price_text("abc"), False)
        self.assertIs(parse_price_text("1 2 3 4"), False)

    def test_cleanup_hint_reads_without_writing(self):
        path = os.path.join(self.home, ".claude", "settings.json")
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"cleanupPeriodDays": 90}, fh)
        before = os.stat(path).st_mtime_ns
        self.assertEqual(usage.cleanup_period_days(), 90)
        self.assertEqual(os.stat(path).st_mtime_ns, before)


if __name__ == "__main__":
    unittest.main()
