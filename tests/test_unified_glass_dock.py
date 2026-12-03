# -*- coding: utf-8 -*-
"""验证 iOS 液态玻璃多主题、Token Monitor 风格顶部/边缘额度栏与跨平台统一统计看板。"""

import datetime
import os
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QObject, QPointF, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from petapp import approval, common, providers as P, strip as S, sync_hub, unified_stats
from petapp.animator import Animator
from petapp.dashboard import ExpandableBreakdownRow, UnifiedStatsPage
from petapp.panel import UsagePanel, panel_qss

APP = QApplication.instance() or QApplication([])


class FakeSettings:
    def __init__(self, **kw):
        self.d = dict(kw)

    def value(self, key, default=None, type=None):
        return self.d.get(key, default)

    def setValue(self, key, val):
        self.d[key] = val


class Fixed(P.Provider):
    def __init__(self, pid, name, icon, kind, wins, panel="providers", fetched=None):
        super().__init__(pid, name)
        self.icon, self.kind, self.wins, self.panel, self.fetched = icon, kind, wins, panel, fetched

    def snapshot(self, now):
        return self.wins, self.fetched, "", ""


class ThemeSystemTests(unittest.TestCase):
    def tearDown(self):
        common.set_theme("light")

    def test_four_themes_cycle_and_qss(self):
        self.assertEqual(common.THEME_ORDER, ("light", "dark", "glass_dark", "glass_light"))
        cur = "light"
        seen = [cur]
        for _ in range(4):
            cur = common.next_theme(cur)
            seen.append(cur)
        self.assertEqual(seen, ["light", "dark", "glass_dark", "glass_light", "light"])

        for t in common.THEME_ORDER:
            self.assertEqual(common.set_theme(t), t)
            pal = common.palette(t)
            self.assertIn("heat_empty", pal)
            self.assertIn("chart_bar", pal)
            self.assertIn("card_alpha", pal)
            self.assertEqual(common.is_glass_theme(t), t.startswith("glass_"))
            self.assertEqual(common.is_dark_theme(t), t in ("dark", "glass_dark"))
            self.assertIn("#card", panel_qss(t))
            self.assertIn("#card", approval.theme_qss(t))

        # Unknown theme falls back cleanly to light
        self.assertEqual(common.set_theme("nonexistent"), "light")


class UnifiedStatsAggregationTests(unittest.TestCase):
    def test_merges_claude_codex_and_sync_store(self):
        today = datetime.date(2026, 12, 3)
        d0 = today.isoformat()
        d1 = (today - datetime.timedelta(days=1)).isoformat()

        claude_local = {
            "ready": True,
            "at": 1000.0,
            "days": {
                d0: {"tokens": 1000, "cost": 2.5, "in": 100, "out": 100, "cr": 700, "cw": 100, "msgs": 5,
                     "models": {"Opus 4.6": [2.5, 1000, 5]}},
                d1: {"tokens": 500, "cost": 1.0, "in": 50, "out": 50, "cr": 350, "cw": 50, "msgs": 2,
                     "models": {"Sonnet 4.6": [1.0, 500, 2]}},
            },
            "r30": {
                "tokens": 1500, "cost": 3.5, "in": 150, "out": 150, "cr": 1050, "cw": 150,
                "msgs": 7, "nsessions": 2,
                "models": [["Opus 4.6", 2.5, 1000, 5], ["Sonnet 4.6", 1.0, 500, 2]],
                "projects": [["claude-pet", 3.5, 1500]],
                "sessions": [["s1", "主会话", 2.5, 1000]],
            },
        }
        codex_local = {
            "ready": True,
            "at": 1000.0,
            "days": {
                d0: {"tokens": 2000, "in": 1800, "out": 200, "cached": 1500, "reasoning": 80, "msgs": 8,
                     "models": {"gpt-5.4": [2000, 8]}},
            },
            "r30": {
                "tokens": 2000, "in": 1800, "out": 200, "cached": 1500, "reasoning": 80,
                "msgs": 8, "nsessions": 1,
                "models": [["gpt-5.4", 2000, 8]],
                "sessions": [["cx1", "Codex 任务", 2000, 8]],
            },
        }
        store = sync_hub.SyncStore(path=None)
        store.devices["mac1"] = {
            "name": "MacBook",
            "last_seen": time.time(),
            "days": {
                d0: {"cost": 1.5, "in": 100, "out": 50, "cr": 300, "cw": 50, "msgs": 3,
                     "models": {"Opus 4.6": [1.5, 500, 3]}, "projects": {"claude-pet": [1.5, 500]}},
            },
            "codex": {d0: [400, 100, 300, 20]},
        }

        res = unified_stats.build_unified_stats(
            claude_local=claude_local, codex_local=codex_local, sync_store=store,
            range_key="r30", trend_days=7, today=today,
        )
        self.assertTrue(res["ready"])
        k = res["kpis"]
        # Claude (1500 + 500 sync) + Codex (2000 + 500 sync) = 4500
        self.assertEqual(k["tokens"], 4500)
        self.assertAlmostEqual(k["cost"], 5.0, places=3)
        self.assertEqual(k["active_days"], 2)
        self.assertEqual(k["streak"], 2)
        self.assertEqual(k["peak_day"][0], d0)
        self.assertEqual(k["peak_day"][1], 4000)
        self.assertIsNotNone(k["cache_hit"])
        self.assertGreater(k["cache_hit"], 0.7)
        self.assertEqual(len(res["tools"]), 2)
        self.assertEqual(len(res["devices"]), 2)
        self.assertEqual(len(res["activity"]["days"]), 371)
        self.assertEqual(len(res["daily_series"]), 7)
        self.assertEqual(res["today_totals"][0], 4000)
        self.assertAlmostEqual(res["today_totals"][1], 4.0, places=3)


class StripDockAndDashboardUITests(unittest.TestCase):
    def tearDown(self):
        common.set_theme("light")

    def _provs(self):
        now = time.time()
        return {
            "claude": Fixed("claude", "Claude", "✳", "claude", [
                {"key": "five_hour", "label": "5 小时", "used": 20.0, "resets_at": now + 3600},
                {"key": "seven_day", "label": "本周", "used": 40.0, "resets_at": now + 3 * 86400},
            ], panel="claude", fetched=now - 60),
            "codex": Fixed("codex", "Codex", "◎", "codex", [
                {"key": "five_hour", "label": "5 小时", "used": 60.0, "resets_at": now + 1800},
                {"key": "seven_day", "label": "本周", "used": 30.0, "resets_at": now + 5 * 86400},
            ], panel="codex", fetched=now - 120),
        }

    def test_strip_ring_edge_dock_classic_and_summary_click(self):
        provs = self._provs()
        meta = {
            "today_tokens": 50_000_000, "today_cost": 42.5,
            "month_tokens": 800_000_000, "month_cost": 612.0,
            "running_count": 1, "active_icons": ["✳"], "tok_s": 88.0,
            "plans": {"claude": "Pro"}, "forecasts": {"claude": "✓ 够用到重置"},
            "sessions": [{"id": "s1", "provider": "claude", "icon": "✳", "title": "测试会话",
                          "meta": "Opus · 刚刚", "tokens": 12_000_000, "ctx_pct": 52.0, "active": True}],
        }
        st = FakeSettings()
        w = S.QuotaStrip(lambda: provs, st, fullscreen_check=lambda: None, stats_fn=lambda: meta)
        self.addCleanup(w.deleteLater)
        w.apply_visibility()

        # Default is top ring pill
        self.assertEqual(w.prefs.style, "ring")
        self.assertEqual(w.prefs.dock, "top")
        self.assertEqual(w.height(), S.COLLAPSED_H)

        # Expand top popover -> has summary rect; clicking summary emits open_dashboard
        got_dash = []
        w.open_dashboard.connect(lambda: got_dash.append(True))
        w.set_expanded(True)
        self.assertIsNotNone(w._summary_rect)
        self.assertGreater(w.height(), S.COLLAPSED_H)
        ev_p = QMouseEvent(QEvent.MouseButtonPress, w._summary_rect.center(), w._summary_rect.center(),
                           Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        ev_r = QMouseEvent(QEvent.MouseButtonRelease, w._summary_rect.center(), w._summary_rect.center(),
                           Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        w.mousePressEvent(ev_p)
        w.mouseReleaseEvent(ev_r)
        self.assertEqual(got_dash, [True])

        # Switch to right edge dock -> vertical dock width = EDGE_DOCK_W when collapsed, wider when expanded
        w.set_expanded(False)
        w.set_dock("right")
        self.assertEqual(w.width(), S.EDGE_DOCK_W)
        w.set_expanded(True)
        self.assertEqual(w.width(), S.POPOVER_W + S.POPOVER_GAP + S.EDGE_DOCK_W)
        self.assertIsNotNone(w._dock_rect)
        self.assertIsNotNone(w._pop_rect)

        # Position calculations for left and right edge docks
        pt_r = S.strip_pos_for((0, 0, 1920, 1080), 68, [0, 0], dock="right", height=300)
        self.assertEqual(pt_r.x(), 1920 - 68)
        pt_l = S.strip_pos_for((0, 0, 1920, 1080), 68, [0, 0], dock="left", height=300)
        self.assertEqual(pt_l.x(), 0)

        # Switch to classic slim bar
        w.set_expanded(False)
        w.set_style("classic")
        self.assertEqual(w.height(), S.CLASSIC_H)

        # Menu exposes new style & dock submenus alongside existing items
        menu = w.build_menu()
        names = [a.text() for a in menu.actions()]
        for want in ("外观样式", "停靠位置", "显示今日用量", "显示活跃会话", "显示项", "排序"):
            self.assertIn(want, names)
        menu.deleteLater()

    def test_usage_panel_dashboard_and_glass_themes_no_overflow(self):
        now = time.time()
        today = datetime.date.today().isoformat()

        class DummyHub(QObject):
            quota_changed = Signal()
            local_changed = Signal()
            remote_changed = Signal()
            quota = {"plan": "pro", "fetched_at": now - 30}
            quota_error = ""
            local = {
                "ready": True, "at": now,
                "days": {today: {"tokens": 250000, "cost": 1.2, "in": 20000, "out": 10000, "cr": 210000, "cw": 10000,
                                 "msgs": 12, "models": {"Opus 4.6": [1.2, 250000, 12]}}},
                "r30": {"tokens": 250000, "cost": 1.2, "in": 20000, "out": 10000, "cr": 210000, "cw": 10000,
                        "msgs": 12, "nsessions": 2, "models": [["Opus 4.6", 1.2, 250000, 12]],
                        "projects": [["claude-pet", 1.2, 250000]], "sessions": [["s1", "Demo", 1.2, 250000]]},
            }
            def source_text(self): return "Anthropic"
            def error_short(self): return ""
            def windows(self): return []
            def window(self, _k): return None
            def stale_note(self): return ""
            def refresh_quota(self, force=False): pass

        class DummyCodex(QObject):
            quota_changed = Signal()
            status_changed = Signal()
            stats_changed = Signal()
            quota = {"plan": "plus", "fetched_at": now - 40}
            error = ""
            local = {
                "ready": True, "at": now,
                "days": {today: {"tokens": 300000, "in": 270000, "out": 30000, "cached": 240000, "reasoning": 5000,
                                 "msgs": 9, "models": {"gpt-5.4": [300000, 9]}}},
                "r30": {"tokens": 300000, "in": 270000, "out": 30000, "cached": 240000, "reasoning": 5000,
                        "msgs": 9, "nsessions": 1, "models": [["gpt-5.4", 300000, 9]],
                        "sessions": [["cx1", "Codex Demo", 300000, 9]]},
            }
            def quota_status(self): return "正常"
            def window(self, _k): return None
            def refresh_quota(self, force=False): pass

        st = FakeSettings()
        provs = self._provs()
        strip = S.QuotaStrip(lambda: provs, st, fullscreen_check=lambda: None)

        class DummyPet:
            def __init__(self):
                self.settings = st
                self.usage = DummyHub()
                self.codex = DummyCodex()
                self.codex_on = True
                self.providers = provs
                self.strip = strip
                self.sync = None
                self.sync_store = None
                self.privacy = False
                self.scale = 0.7
                self.pixel_sharp = True
                self.ambient = type("A", (), {"cpu_percent": 15.0})()
                self.anim = Animator(common.ASSET_DIR, common.DEFAULT_ASSET_DIR)

            def set_theme_mode(self, name):
                common.set_theme(name)
                panel.apply_theme(name)

        pet = DummyPet()
        panel = UsagePanel(pet.usage, pet)
        self.addCleanup(lambda: (pet.anim.release(), panel.close(), panel.deleteLater(), strip.close(), strip.deleteLater()))

        panel.show()
        panel.show_tab("dashboard")
        APP.processEvents()
        self.assertEqual(panel.section, "dashboard")
        self.assertTrue(panel.dashboard_button.isChecked())

        # Click expandable breakdown row toggles detail visibility
        rows = panel.dashboard_page.tool_box.findChildren(ExpandableBreakdownRow)
        self.assertGreaterEqual(len(rows), 2)
        first = rows[0]
        self.assertTrue(first.detail_wrap.isHidden())
        ev = QMouseEvent(QEvent.MouseButtonPress, QPointF(10, 10), QPointF(10, 10),
                         Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        first.mousePressEvent(ev)
        self.assertFalse(first.detail_wrap.isHidden())

        # Switch to Trends view & test mode toggles
        panel.dashboard_page.view_group.button(1).click()
        APP.processEvents()
        self.assertEqual(panel.dashboard_page._view, "trends")
        panel.dashboard_page.tm_group.button(1).click()  # line mode
        panel.dashboard_page.tg_group.button(1).click()  # by model
        APP.processEvents()

        # Cycle through all 4 themes in compact mode (360px) with zero horizontal overflow
        panel.set_panel_mode("compact")
        panel.resize(360, 620)
        for theme in common.THEME_ORDER:
            common.set_theme(theme)
            panel.apply_theme(theme)
            panel.show_settings()
            APP.processEvents()
            sc = panel.settings_page.content_scroll
            self.assertLessEqual(sc.widget().width(), sc.viewport().width())
            panel.show_dashboard()
            APP.processEvents()
            dsc = panel._scroll_areas[panel.page_keys.index(("dashboard", "dashboard"))]
            self.assertLessEqual(dsc.widget().width(), dsc.viewport().width())


if __name__ == "__main__":
    unittest.main()
