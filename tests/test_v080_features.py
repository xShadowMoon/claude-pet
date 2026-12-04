# -*- coding: utf-8 -*-
"""v0.8.0 新特性回归测试：暗夜粉主题、Hanaki 命名、分平台统一统计、通用 Agent 自助接入、预算预警与更新缓存修复。"""

import datetime
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtWidgets import QApplication

from petapp import agent_stats, animator, common
from petapp.dashboard import ExpandableBreakdownRow, PlatformSectionCard, UnifiedStatsPage
from petapp.panel import UsagePanel
from petapp.providers.custom import PRESETS
from petapp.server import BRIDGE, EventServer
from petapp.unified_stats import build_unified_stats


def _app():
    return QApplication.instance() or QApplication([])


class _FakeProvider(QObject):
    changed = Signal()
    alert = Signal(str)

    def __init__(self, pid, kind, name, icon, windows=None, error="", error_kind=""):
        super().__init__()
        self.pid = pid
        self.kind = kind
        self.name = name
        self.icon = icon
        self._windows = list(windows or [])
        self._error = error
        self._error_kind = error_kind
        self.account_email = ""
        self.account_plan = ""
        self.last_source = ""

    def state(self, now=None):
        return {
            "id": self.pid,
            "kind": self.kind,
            "name": self.name,
            "icon": self.icon,
            "ok": bool(self._windows) and not self._error,
            "windows": list(self._windows),
            "error": self._error,
            "error_text": self._error,
            "error_kind": self._error_kind,
            "age": 12.0,
        }

    def refresh(self, force=False):
        pass


class _FakeHub(QObject):
    quota_changed = Signal()
    local_changed = Signal()
    remote_changed = Signal()

    def __init__(self, local):
        super().__init__()
        self.local = local
        self.quota = {"plan": "max", "fetched_at": time.time()}
        self.quota_error = ""

    def window(self, key):
        return None

    def source_text(self):
        return "Anthropic"

    def error_short(self):
        return ""

    def tooltip(self):
        return ""

    def refresh_quota(self, force=False):
        pass


class _FakeCodex(QObject):
    updated = Signal(dict)
    quota_changed = Signal()
    status_changed = Signal()
    stats_changed = Signal()
    local_changed = Signal()

    def __init__(self, local):
        super().__init__()
        self.local = local
        self.quota = {"plan": "plus"}
        self.error = ""
        self.quota_error = ""

    def window(self, key):
        return None

    def quota_status(self):
        return "正常"


class _FakeSecrets:
    def __init__(self):
        self.last_where = "local"
        self._vals = {}

    def get(self, name):
        return self._vals.get(name, "")

    def get_json(self, name):
        return self._vals.get(name)

    def set(self, name, val):
        self._vals[name] = val

    def set_json(self, name, val):
        self._vals[name] = val

    def remove(self, name):
        self._vals.pop(name, None)


class _FakePet:
    def __init__(self, settings, providers, codex_local=None, gemini_local=None, webhook_usage=None):
        self.settings = settings
        self.providers = providers
        self.codex = _FakeCodex(codex_local or {"ready": True, "at": 1.0, "days": {}})
        self.codex_on = True
        self.gemini_local = gemini_local or {"ready": True, "at": 1.0, "found": False, "days": {}, "sessions": []}
        self.webhook_usage = webhook_usage or {}
        self._webhook_usage_at = 1.0
        self.sync_store = None
        self.privacy = False
        self.port = 47828
        self.secrets = _FakeSecrets()
        self.widgets = {}
        self.tracker = mock.Mock(ordered=lambda: [])
        self.tested_kinds = []
        self.budget_values = []
        self.anim = animator.Animator(common.ASSET_DIR, common.DEFAULT_ASSET_DIR)
        self.skin = "default"
        self.scale = 0.7
        self.on_top = True
        self.wander_on = True
        self.physics_on = True
        self.follow_on = False
        self.bubble_on = True
        self.use_walk_art = True
        self.ambient_on = True
        self.sit_reminder_on = True
        self.hud_on = True
        self.quota_alerts_on = True
        self.fetch_quota_on = True
        self.cli_fallback_on = True
        self.sync_hub_on = False
        self.approvals_on = True
        self.approval_wait = 120
        self.dnd = False
        self.sound_on = False
        self.idle_cleanup_min = 30
        self.pixel_sharp = True
        self.focus_on = False
        self.focus_minutes = 25
        self.boss_key = ""
        self.dnd_key = ""
        self.strip = None

    def provider_configs(self):
        return [
            {"id": "antigravity", "kind": "antigravity", "name": "Gemini (AG)", "mode": "auto"},
            {"id": "deepseek", "kind": "deepseek", "name": "DeepSeek"},
        ]

    def save_provider_configs(self, conf):
        pass

    def set_daily_budget(self, amount):
        self.budget_values.append(float(amount))
        self.settings.setValue("daily_budget_usd", float(amount))

    def send_test_agent_event(self, kind="gemini_cli"):
        self.tested_kinds.append(kind)


class TestV080Features(unittest.TestCase):
    def setUp(self):
        _app()
        self._old_theme = common.get_theme()
        self._old_opacity = common.get_glass_opacity()

    def tearDown(self):
        common.set_glass_opacity(self._old_opacity)
        common.set_theme(self._old_theme)

    def test_dark_pink_theme_and_default_light(self):
        self.assertEqual(common.THEME_LABELS["dark"], "☾ 暗夜粉")
        # 暗夜粉边框应偏向玫粉色（R 明显高于 G）
        border = common.THEMES["dark"]["border"]
        self.assertGreater(border[0], border[1] + 50)
        self.assertGreater(border[2], border[1])
        # 默认皮肤展示名改为 Hanaki，同时保留 default 兼容 ID
        skins = {s["id"]: s["label"] for s in animator.list_skins(common.ASSET_DIR, common.DEFAULT_ASSET_DIR)}
        self.assertIn("Hanaki", skins.get("default", ""))

    def test_custom_presets_include_zhipu_and_minimax(self):
        keys = {k for k, _, _ in PRESETS}
        self.assertIn("zhipu", keys)
        self.assertIn("minimax", keys)

    def test_gemini_cli_scanner_and_hooks_install(self):
        with tempfile.TemporaryDirectory() as td:
            chat_dir = Path(td) / ".gemini" / "tmp" / "myproj" / "chats"
            chat_dir.mkdir(parents=True)
            today_iso = datetime.date.today().isoformat()
            chat_payload = {
                "sessionId": "gem-sess-1",
                "messages": [
                    {"type": "user", "content": "帮我重构 unified_stats 模块"},
                    {
                        "type": "gemini",
                        "model": "gemini-2.5-pro",
                        "timestamp": f"{today_iso}T10:20:00Z",
                        "tokens": {"input": 4000, "output": 1200, "cached": 1000, "thoughts": 300, "total": 5500},
                    },
                ],
            }
            (chat_dir / "session-1.json").write_text(json.dumps(chat_payload), encoding="utf-8")

            snap = agent_stats.scan_gemini_cli_stats(home_dir=td)
            self.assertTrue(snap["found"])
            self.assertIn(today_iso, snap["days"])
            self.assertEqual(snap["days"][today_iso]["tokens"], 5500)
            self.assertEqual(snap["days"][today_iso]["cached"], 1000)
            self.assertEqual(snap["sessions"][0]["title"], "帮我重构 unified_stats 模块")

            # 写入 ~/.gemini/settings.json 时应保留用户原有字段
            sfile = Path(td) / ".gemini" / "settings.json"
            sfile.write_text(json.dumps({"theme": "Default", "hooks": {"Custom": [{"foo": 1}]}}), encoding="utf-8")
            ok, path = agent_stats.install_gemini_hooks(port=48999, home_dir=td)
            self.assertTrue(ok)
            self.assertEqual(path, str(sfile))
            st = agent_stats.gemini_hooks_status(home_dir=td)
            self.assertTrue(st["installed"])
            saved = json.loads(sfile.read_text(encoding="utf-8"))
            self.assertEqual(saved["theme"], "Default")
            self.assertIn("Custom", saved["hooks"])
            self.assertIn("48999", json.dumps(saved["hooks"]))

            agent_stats.uninstall_gemini_hooks(home_dir=td)
            self.assertFalse(agent_stats.gemini_hooks_status(home_dir=td)["installed"])
            after = json.loads(sfile.read_text(encoding="utf-8"))
            self.assertEqual(after["theme"], "Default")
            self.assertIn("Custom", after["hooks"])

    def test_webhook_usage_persistence_and_http_endpoint(self):
        with tempfile.TemporaryDirectory() as td:
            uf = os.path.join(td, "agent_usage.json")
            ok = agent_stats.record_webhook_usage(
                "opencode", tokens=18000, cost=0.25, model="gpt-5", project="demo-app", path=uf
            )
            self.assertTrue(ok)
            loaded = agent_stats.load_webhook_usage(uf)
            self.assertIn("opencode", loaded)
            today_iso = datetime.date.today().isoformat()
            self.assertEqual(loaded["opencode"]["days"][today_iso]["tokens"], 18000)

        # 验证 /agent/event HTTP 路由能触发 BRIDGE.agent_event
        srv = EventServer(0)
        port = srv.start()
        received = []
        BRIDGE.agent_event.connect(received.append)
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/agent/event",
                data=json.dumps({"agent": "cursor", "state": "working", "title": "正在改代码"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(body.get("ok"))
            _app().processEvents()
            self.assertEqual(len(received), 1)
            self.assertEqual(received[0]["agent"], "cursor")
            self.assertEqual(received[0]["state"], "working")
        finally:
            BRIDGE.agent_event.disconnect(received.append)
            srv.stop()

    def test_unified_stats_multi_platform_sections_and_ui_layout(self):
        today = datetime.date(2026, 12, 3)
        today_s = today.isoformat()
        c_local = {
            "ready": True, "at": 100.0,
            "r30": {
                "tokens": 500000, "cost": 3.5, "in": 20000, "out": 30000, "cr": 430000, "cw": 20000,
                "msgs": 40, "nsessions": 3,
                "models": [["claude-sonnet-4-6", 3.5, 500000, 40]],
                "projects": [["claude-pet", 3.5, 500000]],
                "sessions": [["s1", "重构面板", 2.0, 300000]],
            },
            "days": {today_s: {"tokens": 500000, "cost": 3.5, "in": 20000, "out": 30000, "cr": 430000, "cw": 20000, "msgs": 40}},
        }
        x_local = {
            "ready": True, "at": 100.0,
            "r30": {
                "tokens": 220000, "in": 190000, "out": 30000, "cached": 120000, "reasoning": 8000,
                "msgs": 18, "nsessions": 2,
                "models": [["gpt-5.3-codex", 220000, 18]],
                "sessions": [["x1", "写单测", 150000, 12]],
            },
            "days": {today_s: {"tokens": 220000, "in": 190000, "out": 30000, "cached": 120000, "reasoning": 8000, "msgs": 18}},
        }
        g_local = {
            "ready": True, "at": 100.0, "found": True,
            "days": {today_s: {"tokens": 80000, "cost": 0.0, "in": 60000, "out": 20000, "cached": 30000, "msgs": 9,
                               "models": {"gemini-2.5-pro": [80000, 9]}, "projects": {"web-ui": [80000, 0.0]}}},
            "sessions": [{"id": "g1", "provider": "antigravity", "icon": "✦", "title": "前端改版", "tokens": 80000, "cost": 0.0, "msgs": 9}],
        }
        wh_usage = {
            "opencode": {
                "name": "OpenCode",
                "days": {today_s: {"tokens": 45000, "cost": 0.4, "msgs": 6, "models": {"qwen-coder": [45000, 0.4, 6]}, "projects": {"cli": [45000, 0.4]}}},
            }
        }
        provs = {
            "claude": _FakeProvider("claude", "claude", "Claude", "✳", windows=[{"label": "5h", "used": 25.0, "frac": 0.75, "level": "good"}]),
            "codex": _FakeProvider("codex", "codex", "Codex", "◎", windows=[{"label": "5h", "used": 10.0, "frac": 0.90, "level": "good"}]),
            "antigravity": _FakeProvider("antigravity", "antigravity", "Gemini (AG)", "✦", windows=[{"label": "Pro", "used": 15.0, "frac": 0.85, "level": "good"}]),
            "deepseek": _FakeProvider("deepseek", "deepseek", "DeepSeek", "◆", windows=[{"label": "余额", "balance": 28.5, "unit": "CNY", "frac": 0.6, "level": "good"}]),
        }

        uni = build_unified_stats(
            claude_local=c_local, codex_local=x_local, providers=provs,
            gemini_local=g_local, webhook_usage=wh_usage, range_key="r30", today=today,
        )
        sec_ids = [s["id"] for s in uni["platform_sections"]]
        self.assertEqual(sec_ids, ["claude", "codex", "antigravity", "deepseek", "agent:opencode"])
        self.assertEqual(uni["kpis"]["tokens"], 500000 + 220000 + 80000 + 45000)
        self.assertAlmostEqual(uni["kpis"]["cost"], 3.9, places=4)
        self.assertEqual(uni["today_totals"][0], 845000)
        self.assertAlmostEqual(uni["today_totals"][1], 3.9, places=4)
        self.assertIn("antigravity", uni["daily_series"][-1]["by_tool"])
        self.assertIn("agent:opencode", uni["daily_series"][-1]["by_tool"])

        # 验证 UI 渲染：每个平台一张 PlatformSectionCard，宽/窄屏 & 4 主题均无横向溢出
        with tempfile.TemporaryDirectory() as td:
            st = QSettings(os.path.join(td, "test.ini"), QSettings.IniFormat)
            pet = _FakePet(st, provs, codex_local=x_local, gemini_local=g_local, webhook_usage=wh_usage)
            hub = _FakeHub(c_local)
            panel = UsagePanel(hub, pet)
            try:
                panel.show()
                for theme in ("light", "dark", "glass_dark", "glass_light"):
                    common.set_theme(theme)
                    panel.apply_theme(theme)
                    for mode, w in (("compact", 360), ("wide", 860)):
                        panel.resize(w, 640)
                        panel.show_dashboard()
                        _app().processEvents()
                        cards = panel.dashboard_page.tool_box.findChildren(PlatformSectionCard)
                        self.assertEqual(len(cards), 5)
                        rows = panel.dashboard_page.tool_box.findChildren(ExpandableBreakdownRow)
                        self.assertGreaterEqual(len(rows), 4)
                        sc = panel._scroll_areas[panel.page_keys.index(("dashboard", "dashboard"))]
                        self.assertLessEqual(sc.widget().width(), sc.viewport().width() + 2)

                # 验证「通用 Agent 自助接入」与「每日花费提醒」在管理页可用、单平台页隐藏
                panel.show_providers("")
                _app().processEvents()
                pp = panel.pages[panel.page_keys.index(("providers", "providers"))]
                self.assertFalse(pp.agent_box.isHidden())
                pp.agent_kind.setCurrentIndex(1)  # cursor
                self.assertIn("cursor", pp.agent_snippet.toPlainText())
                pp.agent_test_btn.click()
                self.assertEqual(pet.tested_kinds, ["cursor"])
                pp.budget_spin.setValue(12.5)
                self.assertIn(12.5, pet.budget_values)

                panel.show_providers("deepseek")
                _app().processEvents()
                self.assertTrue(pp.agent_box.isHidden())
            finally:
                pet.anim.release()
                panel.close()

    def test_glass_themes_true_translucency_across_windows(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage
        from petapp.approval import ApprovalCard
        from petapp.strip import QuotaStrip

        def _render_alpha(w):
            img = QImage(w.size(), QImage.Format_ARGB32_Premultiplied)
            img.fill(Qt.transparent)
            w.render(img)
            return img

        provs = {
            "claude": _FakeProvider("claude", "claude", "Claude", "✳", windows=[{"label": "5h", "used": 25.0, "frac": 0.75, "level": "good"}]),
        }
        c_local = {"ready": True, "at": 1.0, "days": {}, "r30": {"tokens": 1000, "cost": 0.1}}
        with tempfile.TemporaryDirectory() as td:
            st = QSettings(os.path.join(td, "g.ini"), QSettings.IniFormat)
            pet = _FakePet(st, provs)
            hub = _FakeHub(c_local)
            panel = UsagePanel(hub, pet)
            strip = QuotaStrip(lambda: provs, st)
            card = ApprovalCard()
            try:
                for theme in ("glass_dark", "glass_light"):
                    common.set_theme(theme)
                    panel.apply_theme(theme)
                    card.apply_theme(theme)
                    strip.refresh(force=True)

                    panel.show()
                    panel.show_settings()
                    panel.resize(720, 560)
                    _app().processEvents()
                    p_img = _render_alpha(panel)
                    pa = p_img.pixelColor(panel.width() // 2, 42).alpha()
                    self.assertLess(pa, 175, f"{theme} UsagePanel must be genuinely translucent, got {pa}/255")
                    self.assertGreater(pa, 80)

                    strip.show()
                    strip.refresh(force=True)
                    _app().processEvents()
                    s_img = _render_alpha(strip)
                    sa = min(
                        s_img.pixelColor(s_img.width() // 2, 3).alpha(),
                        s_img.pixelColor(s_img.width() // 2, max(0, s_img.height() - 4)).alpha(),
                    )
                    self.assertLess(sa, 180, f"{theme} QuotaStrip must be translucent, got {sa}/255")

                    card.present({"rid": "r1", "sid": "s1", "payload": {"tool_name": "Bash", "tool_input": {"command": "echo hi"}}}, name="demo")
                    _app().processEvents()
                    c_img = _render_alpha(card)
                    ca = c_img.pixelColor(card.width() // 2, 22).alpha()
                    self.assertLess(ca, 180, f"{theme} ApprovalCard must be translucent, got {ca}/255")
            finally:
                pet.anim.release()
                panel.close()
                strip.close()
                card.close()

    def test_work_state_anti_flicker_dwell_and_urgent_preemption(self):
        from petapp.window import Pet, WORK_STATE_MIN_HOLD_S

        played = []

        class _Anim:
            def play(self, gif):
                played.append(gif)

        class _Stub:
            state = "idle"
            base_state = "idle"
            _gif_changed_at = 0.0
            _work_hold_until = 0.0
            tray = None
            anim = _Anim()
            _apply_state = Pet._apply_state

            def _refresh_frame(self):
                pass

            def _resize_to_frame(self):
                pass

            def _update_tray(self, force_tip=False):
                pass

        p = _Stub()
        t = [1000.0]
        with mock.patch("petapp.window.time.time", side_effect=lambda: t[0]):
            # 1) idle -> working 立刻生效
            p._apply_state("working")
            self.assertEqual(p.state, "working")
            self.assertEqual(played, ["03_happy.gif"])

            # 2) 0.3s 后 PostToolUse -> thinking 或 Read -> reading，不闪切 GIF
            t[0] = 1000.3
            p._apply_state("thinking")
            self.assertEqual(p.state, "working")
            self.assertEqual(len(played), 1)
            t[0] = 1000.6
            p._apply_state("reading")
            self.assertEqual(p.state, "working")
            self.assertEqual(len(played), 1)

            # 3) 1.5s 后连续同类动作 running（同 GIF）续期 hold，2.9s 时仍不会因间隙闪回 thinking
            t[0] = 1001.5
            p._apply_state("running")
            self.assertEqual(p.state, "running")
            t[0] = 1002.9
            p._apply_state("thinking")
            self.assertEqual(p.state, "running")

            # 4) 超过续期阈值后（1001.5 + 1.8 = 1003.3），真正进入长思考才平稳切换一次
            t[0] = 1003.5
            p._apply_state("thinking")
            self.assertEqual(p.state, "thinking")
            self.assertEqual(played[-1], "07_shy.gif")

            # 5) 高优先级事件（waiting / done / idle）在 hold 期内也必须立刻抢占
            t[0] = 1003.7
            self.assertLess(t[0], p._work_hold_until)
            p._apply_state("waiting")
            self.assertEqual(p.state, "waiting")
            self.assertEqual(played[-1], "05_surprised.gif")

            # 6) 手动切换（force=True）在 hold 期内也立刻生效
            p._apply_state("working")
            t[0] = 1003.8
            p._apply_state("reading", force=True)
            self.assertEqual(p.state, "reading")
            self.assertEqual(played[-1], "07_shy.gif")

    def test_copilot_provider_discovery_and_parsing(self):
        from petapp.providers import copilot as cp

        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / ".config" / "github-copilot"
            cfg.mkdir(parents=True)
            (cfg / "apps.json").write_text(
                json.dumps({"github.com:Iv1.test": {"oauth_token": "ghu_auto_token_123"}}),
                encoding="utf-8",
            )
            tok, src = cp.discover_copilot_token(secrets=None, home_dir=td, local_appdata="", allow_gh=False)
            self.assertEqual(tok, "ghu_auto_token_123")
            self.assertIn("apps.json", src)

            sec = _FakeSecrets()
            sec.set(cp.SECRET_NAME, "ghp_manual_override_456")
            tok2, src2 = cp.discover_copilot_token(secrets=sec, home_dir=td, local_appdata="", allow_gh=False)
            self.assertEqual(tok2, "ghp_manual_override_456")
            self.assertIn("Token", src2)

        wins, plan = cp.parse_copilot_user({
            "copilot_plan": "individual_pro",
            "quota_reset_date_utc": "2027-01-01T00:00:00Z",
            "quota_snapshots": {
                "premium_interactions": {
                    "entitlement": 300,
                    "remaining": 240,
                    "percent_remaining": 80.0,
                    "unlimited": False,
                },
                "chat": {"unlimited": True},
            },
        })
        self.assertEqual(plan, "individual_pro")
        self.assertEqual(len(wins), 1)
        self.assertEqual(wins[0]["label"], "高级请求")
        self.assertAlmostEqual(wins[0]["used"], 20.0, places=1)
        self.assertIn("240/300", wins[0]["detail"])
        self.assertIsNotNone(wins[0]["resets_at"])

        # 全无限额账号也应返回清晰状态窗口而非报错
        wins_u, _ = cp.parse_copilot_user({
            "copilot_plan": "enterprise",
            "quota_snapshots": {"premium_interactions": {"unlimited": True}},
        })
        self.assertEqual(len(wins_u), 1)
        self.assertIn("无限额", wins_u[0]["detail"])

    def test_opencode_cline_scanners_and_cursor_hooks(self):
        import sqlite3

        today_ts_ms = int(time.time() * 1000)
        today_iso = datetime.date.today().isoformat()

        # 1) OpenCode SQLite 扫描
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td) / ".local" / "share" / "opencode"
            db_dir.mkdir(parents=True)
            db_path = db_dir / "opencode.db"
            conn = sqlite3.connect(str(db_path))
            conn.execute("CREATE TABLE session (id TEXT, title TEXT, directory TEXT)")
            conn.execute("CREATE TABLE message (id TEXT, session_id TEXT, time_created INTEGER, data TEXT)")
            conn.execute("INSERT INTO session VALUES ('oc-1', '重构网关', '/work/gateway')")
            msg_json = json.dumps({
                "modelID": "claude-sonnet-4-6",
                "cost": 0.42,
                "time": {"created": today_ts_ms},
                "tokens": {"input": 10000, "output": 2500, "reasoning": 500, "cache": {"read": 7000, "write": 1000}},
            })
            conn.execute("INSERT INTO message VALUES ('m1', 'oc-1', ?, ?)", (today_ts_ms, msg_json))
            conn.commit()
            conn.close()

            oc = agent_stats.scan_opencode_stats(home_dir=td, appdata_dir="")
            self.assertTrue(oc["found"])
            self.assertEqual(oc["days"][today_iso]["tokens"], 21000)
            self.assertAlmostEqual(oc["days"][today_iso]["cost"], 0.42, places=4)
            self.assertEqual(oc["days"][today_iso]["cached"], 7000)
            self.assertEqual(oc["sessions"][0]["title"], "重构网关")

        # 2) OpenCode 旧版 JSON 目录兜底
        with tempfile.TemporaryDirectory() as td:
            m_dir = Path(td) / ".local" / "share" / "opencode" / "storage" / "message" / "sess-json"
            m_dir.mkdir(parents=True)
            (m_dir / "m1.json").write_text(json.dumps({
                "modelID": "gpt-5",
                "cost": 0.15,
                "time": {"created": today_ts_ms},
                "tokens": {"input": 3000, "output": 1000, "cache": {"read": 500, "write": 0}},
            }), encoding="utf-8")
            oc_j = agent_stats.scan_opencode_stats(home_dir=td, appdata_dir="")
            self.assertTrue(oc_j["found"])
            self.assertEqual(oc_j["days"][today_iso]["tokens"], 4500)

        # 3) Cline / Roo Code taskHistory.json 扫描
        with tempfile.TemporaryDirectory() as td:
            cl_dir = Path(td) / ".config" / "Cursor" / "User" / "globalStorage" / "saoudrizwan.claude-dev" / "state"
            cl_dir.mkdir(parents=True)
            (cl_dir / "taskHistory.json").write_text(json.dumps([
                {
                    "id": "t-1",
                    "ts": today_ts_ms,
                    "task": "给登录页加暗色玻璃主题",
                    "tokensIn": 8000,
                    "tokensOut": 2000,
                    "cacheReads": 4000,
                    "cacheWrites": 500,
                    "totalCost": 0.18,
                    "modelId": "claude-3-7-sonnet",
                }
            ]), encoding="utf-8")
            cl = agent_stats.scan_cline_stats(home_dir=td, appdata_dir="")
            self.assertTrue(cl["found"])
            self.assertEqual(cl["days"][today_iso]["tokens"], 14500)
            self.assertAlmostEqual(cl["days"][today_iso]["cost"], 0.18, places=4)
            self.assertEqual(cl["sessions"][0]["title"], "给登录页加暗色玻璃主题")

        # 4) Cursor 一键 Hook 写入与卸载（保留已有字段）
        with tempfile.TemporaryDirectory() as td:
            cfile = Path(td) / ".cursor" / "hooks.json"
            cfile.parent.mkdir(parents=True)
            cfile.write_text(json.dumps({"version": 1, "hooks": {"customEvent": [{"command": "echo keep"}]}}), encoding="utf-8")
            ok, path = agent_stats.install_cursor_hooks(port=49123, home_dir=td)
            self.assertTrue(ok)
            self.assertEqual(path, str(cfile))
            self.assertTrue(agent_stats.cursor_hooks_status(home_dir=td)["installed"])
            saved = json.loads(cfile.read_text(encoding="utf-8"))
            self.assertIn("customEvent", saved["hooks"])
            self.assertIn("49123", json.dumps(saved["hooks"]))

            agent_stats.uninstall_cursor_hooks(home_dir=td)
            self.assertFalse(agent_stats.cursor_hooks_status(home_dir=td)["installed"])
            after = json.loads(cfile.read_text(encoding="utf-8"))
            self.assertIn("customEvent", after["hooks"])

    def test_unified_stats_local_agents_and_copilot_section(self):
        today = datetime.date(2026, 12, 3)
        today_s = today.isoformat()
        local_agents = {
            "opencode": {
                "ready": True, "at": 100.0, "found": True,
                "days": {today_s: {"tokens": 30000, "cost": 0.5, "in": 20000, "out": 10000, "cached": 5000, "msgs": 4,
                                   "models": {"qwen3-coder": [30000, 0.5, 4]}, "projects": {"api": [30000, 0.5]}}},
                "sessions": [{"id": "oc1", "provider": "opencode", "icon": "⌘", "title": "修路由", "tokens": 30000, "cost": 0.5, "msgs": 4}],
            },
            "cline": {
                "ready": True, "at": 100.0, "found": True,
                "days": {today_s: {"tokens": 20000, "cost": 0.3, "in": 15000, "out": 5000, "cached": 2000, "msgs": 2,
                                   "models": {"claude-sonnet": [20000, 0.3, 2]}, "projects": {"Cline": [20000, 0.3]}}},
                "sessions": [{"id": "cl1", "provider": "cline", "icon": "⚡", "title": "改表单", "tokens": 20000, "cost": 0.3, "msgs": 2}],
            },
        }
        provs = {
            "copilot": _FakeProvider("copilot", "copilot", "Copilot", "⌘",
                                     windows=[{"label": "高级请求", "used": 25.0, "frac": 0.75, "level": "good", "detail": "剩 225/300"}]),
        }
        uni = build_unified_stats(
            claude_local={"ready": True, "at": 1.0, "days": {}},
            codex_local={"ready": True, "at": 1.0, "days": {}},
            providers=provs,
            local_agents=local_agents,
            range_key="r30",
            today=today,
        )
        sec_ids = [s["id"] for s in uni["platform_sections"]]
        self.assertIn("copilot", sec_ids)
        self.assertIn("agent:opencode", sec_ids)
        self.assertIn("agent:cline", sec_ids)
        self.assertEqual(uni["kpis"]["tokens"], 50000)
        self.assertAlmostEqual(uni["kpis"]["cost"], 0.8, places=4)
        self.assertEqual(uni["today_totals"][0], 50000)
        cp_sec = next(s for s in uni["platform_sections"] if s["id"] == "copilot")
        self.assertIn("高级请求", cp_sec["note"])

    def test_glass_opacity_slider_dynamic_alpha_and_copilot_ui(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage
        from petapp.approval import ApprovalCard
        from petapp.strip import QuotaStrip

        def _render(w):
            img = QImage(w.size(), QImage.Format_ARGB32_Premultiplied)
            img.fill(Qt.transparent)
            w.render(img)
            return img

        provs = {
            "claude": _FakeProvider("claude", "claude", "Claude", "✳", windows=[{"label": "5h", "used": 25.0, "frac": 0.75, "level": "good"}]),
            "copilot": _FakeProvider("copilot", "copilot", "Copilot", "⌘", windows=[{"label": "高级请求", "used": 15.0, "frac": 0.85, "level": "good"}]),
        }
        c_local = {"ready": True, "at": 1.0, "days": {}, "r30": {"tokens": 1000, "cost": 0.1}}
        with tempfile.TemporaryDirectory() as td:
            st = QSettings(os.path.join(td, "op.ini"), QSettings.IniFormat)
            pet = _FakePet(st, provs)
            hub = _FakeHub(c_local)
            panel = UsagePanel(hub, pet)
            strip = QuotaStrip(lambda: provs, st)
            card = ApprovalCard()
            try:
                common.set_theme("glass_dark")
                panel.apply_theme("glass_dark")
                panel.show()
                panel.show_settings()
                panel.resize(720, 560)

                # 滑块调到 30%（更通透）vs 80%（更实）应动态改变像素 alpha
                panel.settings_page.glass_opacity_slider.setValue(30)
                card.apply_theme("glass_dark")
                strip.show()
                strip.refresh(force=True)
                card.present({"rid": "r1", "sid": "s1", "payload": {"tool_name": "Bash", "tool_input": {"command": "ls"}}}, name="demo")
                _app().processEvents()
                pa_low = _render(panel).pixelColor(panel.width() // 2, 42).alpha()
                sa_low = _render(strip).pixelColor(strip.width() // 2, strip.height() // 2).alpha()
                ca_low = _render(card).pixelColor(card.width() // 2, 22).alpha()

                panel.settings_page.glass_opacity_slider.setValue(80)
                card.apply_theme("glass_dark")
                strip.refresh(force=True)
                _app().processEvents()
                pa_high = _render(panel).pixelColor(panel.width() // 2, 42).alpha()
                sa_high = _render(strip).pixelColor(strip.width() // 2, strip.height() // 2).alpha()
                ca_high = _render(card).pixelColor(card.width() // 2, 22).alpha()

                self.assertLess(pa_low + 40, pa_high)
                self.assertLess(sa_low + 30, sa_high)
                self.assertLess(ca_low + 40, ca_high)

                # 验证 ProvidersPage 中 Copilot 总开关/抽屉 与 Cursor 一键接入按钮
                panel.show_providers("")
                _app().processEvents()
                pp = panel.pages[panel.page_keys.index(("providers", "providers"))]
                self.assertFalse(pp.cp_box.isHidden())
                self.assertFalse(pp.cp_on.isHidden())
                pp.agent_kind.setCurrentIndex(1)  # cursor
                _app().processEvents()
                self.assertFalse(pp.agent_gemini_btn.isHidden())
                self.assertIn("Cursor", pp.agent_gemini_btn.text())

                panel.show_providers("copilot")
                _app().processEvents()
                self.assertFalse(pp.cp_box.isHidden())
                self.assertTrue(pp.ds_box.isHidden())
            finally:
                pet.anim.release()
                panel.close()
                strip.close()
                card.close()


if __name__ == "__main__":
    unittest.main()
