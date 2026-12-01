# -*- coding: utf-8 -*-
"""验证屏幕顶部额度条：格子内容、灰色原因、顺序和隐藏、位置、全屏时藏起来、点格子打开面板。"""

import os
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication

from petapp import providers as P
from petapp import strip as S

APP = QApplication.instance() or QApplication([])


class FakeSettings:
    def __init__(self, **kw):
        self.d = dict(kw)

    def value(self, key, default=None, type=None):
        return self.d.get(key, default)

    def setValue(self, key, val):
        self.d[key] = val


class Fixed(P.Provider):
    def __init__(self, pid, name, wins, kind="", panel="providers", fetched=None):
        super().__init__(pid, name)
        self.wins, self.err, self.panel, self.fetched = wins, kind, panel, fetched

    def snapshot(self, now):
        return self.wins, self.fetched, self.err, ""


def provs():
    now = time.time()
    return {
        "claude": Fixed("claude", "Claude", [{"key": "five_hour", "label": "5 小时", "used": 40.0,
                                              "resets_at": now + 2 * 3600 + 600},
                                             {"key": "seven_day", "label": "本周", "used": 85.0,
                                              "resets_at": now + 3 * 86400}],
                        panel="claude", fetched=now - 150),
        "codex": Fixed("codex", "Codex", [], kind="login", panel="codex"),
        "deepseek": Fixed("deepseek", "DeepSeek", [{"key": "b", "label": "余额（CNY）", "balance": 110.0,
                                                    "unit": "CNY", "frac": 0.9, "detail": "赠送 10.00 · 充值 100.00"}]),
    }


class CellTests(unittest.TestCase):
    def test_cell_model(self):
        now = time.time()
        p = provs()
        c = S.cell_model(p["claude"].state(now), now)
        self.assertEqual((c["value"], c["level"], c["grey"]), ("剩 60%", "good", False))
        self.assertEqual(c["countdown"], "2:10")
        self.assertEqual(len(c["rows"]), 2)
        self.assertEqual(c["rows"][1]["level"], "bad")
        self.assertEqual(c["age"], "2 分钟前")
        self.assertEqual(S.cell_model(p["claude"].state(now), now, countdown=False)["countdown"], "")
        g = S.cell_model(p["codex"].state(now), now)
        self.assertTrue(g["grey"])
        self.assertEqual((g["reason"], g["value"], g["rows"]), ("需要登录", "", []))
        d = S.cell_model(p["deepseek"].state(now), now)
        self.assertEqual(d["value"], "¥110.00")
        self.assertIn("充值", d["rows"][0]["detail"])

    def test_prefs_order_hidden_saved(self):
        st = FakeSettings()
        pr = S.StripPrefs(st)
        ids = ["claude", "codex", "deepseek"]
        pr.move(ids, "deepseek", -1)
        self.assertEqual(pr.arrange(ids), ["claude", "deepseek", "codex"])
        pr.hidden.add("codex")
        pr.save()
        again = S.StripPrefs(st)
        self.assertEqual(again.visible(ids + ["new"]), ["claude", "deepseek", "new"])

    def test_position(self):
        pt = S.strip_pos_for((0, 0, 1920, 1080), 400, [0, 0])
        self.assertEqual((pt.x(), pt.y()), (760, 0))
        pt = S.strip_pos_for((1920, 0, 1280, 1024), 400, [5000, -50])   # 拖出屏幕外也拉回来
        self.assertEqual((pt.x(), pt.y()), (1920 + 1280 - 400, 0))


class StripWidgetTests(unittest.TestCase):
    def make(self, fs=None, **settings):
        p = provs()
        w = S.QuotaStrip(lambda: p, FakeSettings(**settings), fullscreen_check=fs or (lambda: None))
        self.addCleanup(w.deleteLater)
        return w

    def test_collapsed_and_expanded(self):
        w = self.make()
        w.apply_visibility()
        self.assertTrue(w.isVisible())
        self.assertEqual(w.height(), S.COLLAPSED_H)
        small = w.width()
        w.set_expanded(True)
        self.assertGreater(w.height(), S.COLLAPSED_H)
        self.assertGreater(w.width(), 0)
        self.assertNotEqual((w.width(), w.height()), (small, S.COLLAPSED_H))

    def test_auto_hide_edge_mode(self):
        w = self.make(strip_auto_hide=True)
        w.apply_visibility()
        self.assertEqual((w.width(), w.height()), (S.AUTO_HIDE_W, S.AUTO_HIDE_H))
        w.set_expanded(True)
        self.assertGreater(w.height(), S.COLLAPSED_H)
        w.set_expanded(False)
        self.assertEqual(w.height(), S.AUTO_HIDE_H)

    def test_click_cell_opens_page(self):
        w = self.make()
        w.set_expanded(True)
        got = []
        w.open_page.connect(lambda page, pid: got.append((page, pid)))
        rect, cell = w._rects[0]
        self.assertEqual(w.cell_at(rect.center())["id"], "claude")
        w.open_page.emit(cell["panel"], cell["id"])
        self.assertEqual(got, [("claude", "claude")])

    def test_hidden_when_fullscreen_or_disabled(self):
        geo = APP.primaryScreen().geometry()
        full = (geo.left(), geo.top(), geo.right() + 1, geo.bottom() + 1)
        state = {"fs": None}
        w = self.make(fs=lambda: state["fs"])
        w._check_fullscreen()
        self.assertTrue(w.isVisible())
        state["fs"] = full
        w._check_fullscreen()
        self.assertFalse(w.isVisible())
        state["fs"] = None
        w._check_fullscreen()
        self.assertTrue(w.isVisible())
        w.set_enabled(False)
        self.assertFalse(w.isVisible())

    def test_menu_builds(self):
        w = self.make()
        names = [a.text() for a in w.build_menu().actions()]
        for want in ("显示项", "排序", "重置倒计时", "贴边自动收起", "居中置顶", "隐藏额度条"):
            self.assertIn(want, names)

    def test_signal_driven_refresh(self):
        p = provs()
        w = S.QuotaStrip(lambda: p, FakeSettings(), fullscreen_check=lambda: None)
        self.addCleanup(w.deleteLater)
        self.assertEqual(w.cells[0]["value"], "剩 60%")
        p["claude"].wins[0]["used"] = 75.0
        p["claude"].changed.emit()
        self.assertEqual(w.cells[0]["value"], "剩 25%")

    def test_hud_dynamic_extra_providers(self):
        from petapp.hud import QuotaHud, ROW_H
        hud = QuotaHud()
        self.addCleanup(hud.deleteLater)
        base_h = hud.height()
        p = provs()
        hud.set_extra_providers([p["deepseek"].state()])
        self.assertEqual(hud.height(), base_h + ROW_H)
        self.assertIn("DeepSeek", hud.toolTip())
        hud.set_extra_providers([])
        self.assertEqual(hud.height(), base_h)

    def test_providers_page_ui_smoke(self):
        from petapp import common
        from petapp.panel import ProvidersPage
        from petapp.secret_store import MemoryStore, SecretStore

        class FakePet:
            def __init__(self):
                self.settings = FakeSettings()
                self.secrets = SecretStore(primary=False, fallback=MemoryStore())
                self.providers = {}
                self.confs = [{"id": "claude", "kind": "claude"}, {"id": "codex", "kind": "codex"}]
                self.proxy = ""
                self.alert_args = None

            def provider_configs(self):
                return list(self.confs)

            def save_provider_configs(self, conf):
                self.confs = list(conf)

            def set_proxy_url(self, url):
                self.proxy = common.normalize_proxy(url)
                self.settings.setValue("proxy_url", self.proxy)
                return self.proxy

            def set_alert_prefs(self, low, refill):
                self.alert_args = (low, refill)

        pet = FakePet()
        page = ProvidersPage(pet)
        self.addCleanup(page.deleteLater)
        page.refresh()
        # 1. 勾选 Antigravity
        page.ag_on.setChecked(True)
        self.assertTrue(any(c["kind"] == "antigravity" for c in pet.confs))
        # 2. 保存代理
        page.proxy_edit.setText("127.0.0.1:7890")
        page._save_proxy()
        self.assertEqual(pet.proxy, "http://127.0.0.1:7890")
        # 3. 预设填入 + 新增 + 编辑
        idx = page.cu_preset.findData("openrouter")
        page.cu_preset.setCurrentIndex(idx)
        self.assertEqual(page.cu_name.text(), "OpenRouter")
        page._add_custom()
        self.assertTrue(any(c["kind"] == "custom" and c["name"] == "OpenRouter" for c in pet.confs))
        cid = next(c["id"] for c in pet.confs if c["kind"] == "custom")
        page._edit_custom(cid)
        self.assertEqual(page._editing_custom, cid)
        page.cu_name.setText("OR-Edited")
        page._add_custom()
        self.assertTrue(any(c["id"] == cid and c["name"] == "OR-Edited" for c in pet.confs))
        page.deleteLater()
        APP.processEvents()

    def test_collapsible_box_toggle(self):
        from PySide6.QtWidgets import QLabel
        from petapp.panel import CollapsibleBox

        box = CollapsibleBox("测试折叠", expanded=False)
        box.body_lay.addWidget(QLabel("内容"))
        self.assertFalse(box._expanded)
        self.assertTrue(box.body.isHidden())
        box.toggle_btn.click()
        self.assertTrue(box._expanded)
        self.assertFalse(box.body.isHidden())
        box.set_expanded(False)
        self.assertFalse(box._expanded)
        self.assertTrue(box.body.isHidden())
        box.close()
        box.deleteLater()
        APP.processEvents()

    def test_animator_default_fallback_and_reload(self):
        import shutil
        import tempfile
        from petapp.animator import Animator
        from petapp.common import DEFAULT_ASSET_DIR

        with tempfile.TemporaryDirectory() as tmp:
            # 1. 空 assets/ 时自动回退到内置默认像素角色
            anim = Animator(tmp, fallback_dir=DEFAULT_ASSET_DIR, pixel_sharp=True, skin="default")
            self.assertEqual(anim.active_skin_id(), "default")
            self.assertFalse(anim.has_custom_assets())
            self.assertTrue(anim.play("06_idle.gif"))
            anim.set_scale(0.5)
            pix = anim.frame()
            self.assertFalse(pix.isNull())
            self.assertEqual((pix.width(), pix.height()), (120, 120))

            # 2. 保存一套多皮肤到 assets/skins/小猫/（仅放 1 张图），切换后缺动作回退到同皮肤而非默认角色
            cat_dir = os.path.join(tmp, "skins", "小猫")
            os.makedirs(cat_dir, exist_ok=True)
            cat_idle = os.path.join(cat_dir, "06_idle.gif")
            shutil.copy2(os.path.join(DEFAULT_ASSET_DIR, "06_idle.gif"), cat_idle)
            ids = [s["id"] for s in anim.available_skins()]
            self.assertEqual(ids, ["default", "preset/cat", "preset/bot", "skins/小猫"])

            anim.set_skin("skins/小猫")
            self.assertEqual(anim.active_skin_id(), "skins/小猫")
            self.assertEqual(anim.resolve_path("01_dizzy.gif"), cat_idle)
            self.assertTrue(anim.play("01_dizzy.gif"))

            # 3. 根目录兼容旧素材同时存在时，可自由在 default / root / skins/小猫 间切换
            root_idle = os.path.join(tmp, "06_idle.gif")
            shutil.copy2(os.path.join(DEFAULT_ASSET_DIR, "06_idle.gif"), root_idle)
            ids2 = [s["id"] for s in anim.available_skins()]
            self.assertEqual(ids2, ["default", "preset/cat", "preset/bot", "root", "skins/小猫"])
            anim.set_skin("root")
            self.assertEqual(anim.resolve_path("02_smug.gif"), root_idle)
            anim.set_skin("default")
            self.assertEqual(anim.active_skin_id(), "default")

            anim.set_pixel_sharp(False)
            self.assertFalse(anim.pixel_sharp)
            anim.release()
            APP.processEvents()

    def test_disabled_provider_hidden_from_strip(self):
        p_on = Fixed("claude", "Claude", [{"key": "5h", "label": "5 小时", "used": 30}], panel="claude")
        p_off = Fixed("codex", "Codex", [], kind="off", panel="codex")
        w = S.QuotaStrip(lambda: {"claude": p_on, "codex": p_off}, FakeSettings(), fullscreen_check=lambda: False)
        self.addCleanup(w.close)
        # 未开启的 Codex 不应出现在顶部额度条和菜单里
        self.assertEqual([c["id"] for c in w.cells], ["claude"])
        menu = w.build_menu()
        show_menu = next(a.menu() for a in menu.actions() if a.text() == "显示项")
        self.assertEqual([a.text() for a in show_menu.actions()], ["Claude"])

    def test_settings_page_smoke(self):
        from petapp.panel import SettingsPage

        class FakeAnim:
            def has_custom_assets(self): return False

        class FakeStrip:
            def __init__(self):
                self.prefs = S.StripPrefs(FakeSettings())
            def _toggle_auto_hide(self, on): self.prefs.auto_hide = on
            def _toggle_countdown(self, on): self.prefs.countdown = on

        class FakePet:
            scale = 0.7
            pixel_sharp = True
            on_top = True
            bubble_on = True
            hud_on = True
            use_walk_art = True
            privacy = False
            wander_on = True
            follow_on = False
            physics_on = True
            quota_alerts_on = True
            ambient_on = True
            sit_reminder_on = True
            sound_on = False
            dnd = False
            focus_on = False
            focus_minutes = 25
            codex_on = False
            approvals_on = True
            fetch_quota_on = True
            cli_fallback_on = True
            approval_wait = 120
            idle_cleanup_min = 30
            sync = None
            _updater = None
            _update_status_text = ""

            def __init__(self):
                self.anim = FakeAnim()
                self.strip = FakeStrip()
                self.calls = []

            def _toggle(self, attr, key, checked):
                setattr(self, attr, checked)
                self.calls.append((key, checked))

            def set_pixel_sharp(self, on):
                self.pixel_sharp = on
                self.calls.append(("pixel_sharp", on))

            def set_strip_on(self, on):
                self.strip.prefs.enabled = on
                self.calls.append(("strip", on))

        pet = FakePet()
        page = SettingsPage(pet)
        page.refresh()
        self.assertFalse(page.chk_codex.isChecked())
        page.chk_codex.setChecked(True)
        self.assertTrue(pet.codex_on)
        page.chk_sharp.setChecked(False)
        self.assertFalse(pet.pixel_sharp)
        page.deleteLater()
        APP.processEvents()

    def test_system_page_visual_tiles(self):
        from petapp.panel import SystemPage

        class FakeSysInfo:
            def __init__(self):
                self.data = {
                    "cpu": 18.0,
                    "mem": (16 * 1024 ** 3, 32 * 1024 ** 3, 50.0),
                    "gpu": {"name": "NVIDIA GeForce RTX 5070 Ti", "util": 28.0, "temp": 50.0,
                            "mem_used": 7270.0, "mem_total": 16281.0},
                    "disk": (486.8 * 1024 ** 3, 592.7 * 1024 ** 3, 82.1, "C:"),
                    "net": (15 * 1024, 830 * 1024),
                    "boot": time.time() - 3600 * 5,
                }

        page = SystemPage(FakeSysInfo())
        page.refresh()
        self.assertEqual(page.tiles["gpu"][2].text(), "RTX 5070 Ti")
        self.assertEqual(page.tiles["gpu"][4].text(), "50°C")
        self.assertEqual(page.tiles["disk"][4].text(), "C:")
        self.assertIn("↑", page.net.text())
        self.assertIn("⏱", page.misc.text())
        page.deleteLater()
        APP.processEvents()

    def test_bubble_duration_and_hover_pause(self):
        from PySide6.QtCore import QPoint
        from petapp.bubble import Bubble, reading_duration_ms

        self.assertGreaterEqual(reading_duration_ms("短"), 5000)
        self.assertGreater(reading_duration_ms("这是一段比较长的回复总结用来确认阅读时长会自动拉长"), reading_duration_ms("短"))
        self.assertLessEqual(reading_duration_ms("x" * 500), 14000)

        b = Bubble()
        b.say("正在运行测试，请稍候查看完整说明", duration_ms=4000)
        self.assertTrue(b.isVisible())
        self.assertGreaterEqual(b._last_duration_ms, 6000)

        # 模拟鼠标悬停在气泡内：超时时暂不隐藏
        inside = b.frameGeometry().center()
        b._is_hovered = lambda cursor_pos=None: b.isVisible() and b.frameGeometry().contains(inside)
        b._on_timeout()
        self.assertTrue(b.isVisible())

        # 移开鼠标：超时正常收起
        outside = QPoint(b.frameGeometry().right() + 200, b.frameGeometry().bottom() + 200)
        b._is_hovered = lambda cursor_pos=None: b.isVisible() and b.frameGeometry().contains(outside)
        b._on_timeout()
        self.assertFalse(b.isVisible())
        b.deleteLater()
        APP.processEvents()

    def test_usage_panel_dynamic_provider_bar_and_focus(self):
        from PySide6.QtCore import QObject, Signal
        from petapp.panel import UsagePanel
        from petapp.secret_store import MemoryStore, SecretStore

        class DummyHub(QObject):
            quota_changed = Signal()
            local_changed = Signal()
            remote_changed = Signal()
            quota = None
            local = {}
            quota_error = ""
            def window(self, k): return None
            def windows(self): return []
            def stale_note(self): return ""
            def error_short(self): return ""
            def source_text(self): return ""
            def refresh_quota(self, force=False): pass

        class DummyCodex(QObject):
            quota_changed = Signal()
            status_changed = Signal()
            stats_changed = Signal()
            quota = None
            local = {}
            error = ""
            enabled = False
            def window(self, k): return None
            def quota_status(self): return ""
            def refresh_quota(self, force=False): pass

        class DummyTracker:
            sessions = {}
            def ordered(self): return []

        class DummyPet:
            codex_on = False
            ambient = type("A", (), {"cpu_percent": 10.0})()
            sync = None
            sync_store = None
            widgets = {}
            stats = {}
            scale = 0.7
            pixel_sharp = True

            def __init__(self):
                self.settings = FakeSettings()
                self.secrets = SecretStore(primary=False, fallback=MemoryStore())
                self.codex = DummyCodex()
                self.tracker = DummyTracker()
                p_ag = Fixed("antigravity", "Gemini (AG)", [{"key": "g5", "label": "Gemini 5 小时", "used": 25}])
                p_ag.icon = "✦"
                p_ag.kind = "antigravity"
                p_ag.account_email = ""
                p_ag.account_plan = ""
                p_ag.last_source = "本机"
                p_ds = Fixed("deepseek", "DeepSeek", [{"key": "cny", "label": "余额", "balance": 11.4, "unit": "CNY"}])
                p_ds.icon = "◆"
                p_ds.kind = "deepseek"
                self.providers = {"antigravity": p_ag, "deepseek": p_ds}
                self._confs = [{"id": "antigravity", "kind": "antigravity"}, {"id": "deepseek", "kind": "deepseek"}]

            def provider_configs(self): return list(self._confs)
            def save_provider_configs(self, c): self._confs = list(c)

        pet = DummyPet()
        hub = DummyHub()
        panel = UsagePanel(hub, pet)
        panel.show()
        APP.processEvents()

        # Codex 关闭时不显示 Codex；Gemini 与 DeepSeek 各占独立小图标，外加 ＋ 管理
        self.assertEqual(list(panel.provider_buttons.keys()), ["claude", "antigravity", "deepseek", "__manage__"])
        self.assertNotIn("codex", panel.provider_buttons)

        # 点 Gemini 图标 -> 只看 Gemini 卡片和设置
        panel.provider_buttons["antigravity"].click()
        APP.processEvents()
        pp = panel.pages[panel.page_keys.index(("providers", "providers"))]
        self.assertEqual(pp._focus, "antigravity")
        self.assertFalse(pp.ag_box.isHidden())
        self.assertTrue(pp.ds_box.isHidden())
        self.assertTrue(pp.net_box.isHidden())

        # 点 DeepSeek 图标 -> 只看 DeepSeek 卡片和设置
        panel.provider_buttons["deepseek"].click()
        APP.processEvents()
        self.assertEqual(pp._focus, "deepseek")
        self.assertFalse(pp.ds_box.isHidden())
        self.assertTrue(pp.ag_box.isHidden())

        # 点 ＋ 管理图标 -> 显示全部配置抽屉
        panel.provider_buttons["__manage__"].click()
        APP.processEvents()
        self.assertEqual(pp._focus, "")
        self.assertFalse(pp.ag_box.isHidden())
        self.assertFalse(pp.ds_box.isHidden())
        self.assertFalse(pp.net_box.isHidden())

        # 开启 Codex 后来源栏立刻出现 Codex
        pet.codex_on = True
        panel.bind_providers()
        self.assertIn("codex", panel.provider_buttons)

        panel.close()
        panel.deleteLater()
        APP.processEvents()

    def test_settings_page_visual_skin_slots(self):
        import tempfile
        from petapp.animator import Animator, SKIN_SLOTS
        from petapp.common import DEFAULT_ASSET_DIR
        from petapp.panel import SettingsPage

        with tempfile.TemporaryDirectory() as tmp:
            anim = Animator(tmp, fallback_dir=DEFAULT_ASSET_DIR, pixel_sharp=True, skin="default")
            called = []

            class FakePet:
                scale = 0.7
                pixel_sharp = True
                def __init__(self):
                    self.anim = anim
                    self.strip = None
                def replace_skin_slot_interactive(self, fname, label):
                    called.append((fname, label))

            page = SettingsPage(FakePet())
            page.refresh()
            self.assertEqual(len(page.skin_slot_btns), len(SKIN_SLOTS))
            self.assertFalse(page.skin_slot_btns["06_idle.gif"].icon().isNull())
            page.skin_slot_btns["06_idle.gif"].click()
            self.assertEqual(called, [("06_idle.gif", "待机")])
            self.assertFalse(page.advanced_box._expanded)
            anim.release()
            page.deleteLater()
            APP.processEvents()

    def test_settings_theme_toggle_no_horizontal_overflow_and_update_badge(self):
        from PySide6.QtCore import QObject, Signal
        from petapp.animator import Animator
        from petapp.common import ASSET_DIR, DEFAULT_ASSET_DIR, set_theme
        from petapp.panel import UsagePanel

        class DummyHub(QObject):
            quota_changed = Signal()
            local_changed = Signal()
            remote_changed = Signal()
            quota = None
            local = {}
            quota_error = ""
            def source_text(self): return ""
            def error_short(self): return ""
            def refresh_quota(self, force=False): pass

        class DummyCodex(QObject):
            quota_changed = Signal()
            status_changed = Signal()
            stats_changed = Signal()
            quota = None
            local = {}
            error = ""
            def quota_status(self): return ""
            def window(self, _k): return None

        class DummyPet:
            def __init__(self):
                self.settings = FakeSettings()
                self.codex = DummyCodex()
                self.codex_on = False
                self.ambient = type("A", (), {"cpu_percent": None})()
                self.providers = {}
                self.anim = Animator(ASSET_DIR, DEFAULT_ASSET_DIR)
                self.scale = 0.7
                self.pixel_sharp = True
                self.strip = None
                self._available_update = None
                self._update_status_text = ""
                self._updater = None

        set_theme("light")
        pet = DummyPet()
        panel = UsagePanel(DummyHub(), pet)
        panel.resize(360, 640)
        panel.show()
        panel.show_settings()
        APP.processEvents()

        sc = panel._scroll_areas[panel.page_keys.index(("settings", "settings"))]
        self.assertLessEqual(sc.widget().width(), sc.viewport().width())
        self.assertFalse(panel.settings_page.advanced_box._expanded)

        set_theme("dark")
        panel.apply_theme("dark")
        APP.processEvents()
        self.assertLessEqual(sc.widget().width(), sc.viewport().width())

        panel.settings_page.advanced_box.set_expanded(True)
        sc.sync_width()
        APP.processEvents()
        self.assertLessEqual(sc.widget().width(), sc.viewport().width())

        set_theme("light")
        panel.apply_theme("light")
        APP.processEvents()
        self.assertLessEqual(sc.widget().width(), sc.viewport().width())

        panel.set_update_badge(True, "v0.4.9")
        self.assertEqual(panel.settings_button.text(), "⚙•")
        self.assertTrue(panel.settings_button.property("hasUpdate"))
        panel.set_update_badge(False)
        self.assertEqual(panel.settings_button.text(), "⚙")

        pet.anim.release()
        panel.close()
        panel.deleteLater()
        APP.processEvents()

    def test_welcome_dialog_apply_selections(self):
        from petapp.onboarding import WelcomeDialog

        calls = []

        class FakePet:
            def __init__(self):
                self.settings = FakeSettings()
                self.codex_on = False
                self._confs = []
            def connect_claude_hooks(self, quiet=False):
                calls.append(("hooks", quiet))
                return True, "ok"
            def _toggle(self, attr, key, on):
                setattr(self, attr, on)
                calls.append(("toggle", attr, on))
            def provider_configs(self):
                return list(self._confs)
            def save_provider_configs(self, confs):
                self._confs = list(confs)
                calls.append(("providers", len(confs)))
            def set_autostart(self, on):
                calls.append(("autostart", on))

        pet = FakePet()
        dlg = WelcomeDialog(pet, {
            "claude_installed": True,
            "claude_connected": False,
            "codex_installed": True,
            "antigravity_detected": True,
            "is_windows": True,
        })
        self.assertTrue(dlg.chk_claude.isChecked())
        self.assertTrue(dlg.chk_codex.isChecked())
        self.assertTrue(dlg.chk_ag.isChecked())
        self.assertFalse(dlg.chk_autostart.isChecked())

        dlg.apply_selections()
        self.assertIn(("hooks", True), calls)
        self.assertIn(("toggle", "codex_on", True), calls)
        self.assertTrue(any(c.get("kind") == "antigravity" for c in pet._confs))
        self.assertTrue(pet.settings.value("onboarded_v1"))
        dlg.deleteLater()
        APP.processEvents()

    def test_strip_reorder_skips_disabled_and_overview_page(self):
        from PySide6.QtCore import QObject, Signal
        from petapp.animator import Animator
        from petapp.common import ASSET_DIR, DEFAULT_ASSET_DIR
        from petapp.panel import UsagePanel

        s = FakeSettings()
        p_cl = Fixed("claude", "Claude", [{"key": "5h", "label": "5h", "used": 20, "frac": 0.8, "level": "good"}])
        p_cl.kind, p_cl.icon = "claude", "✳"
        p_cx = Fixed("codex", "Codex", [], kind="off", panel="codex")
        p_cx.kind, p_cx.icon = "codex", "◎"
        p_ag = Fixed("antigravity", "Antigravity", [{"key": "g", "label": "Gemini", "used": 10, "frac": 0.9, "level": "good"}])
        p_ag.kind, p_ag.icon = "antigravity", "✦"
        p_ds = Fixed("deepseek", "DeepSeek", [{"key": "cny", "label": "余额", "balance": 12.0, "unit": "CNY", "level": "good"}])
        p_ds.kind, p_ds.icon = "deepseek", "◆"

        provs = {"claude": p_cl, "codex": p_cx, "antigravity": p_ag, "deepseek": p_ds}
        strip = S.QuotaStrip(lambda: provs, s, fullscreen_check=lambda: None)
        self.assertEqual([c["id"] for c in strip.cells], ["claude", "antigravity", "deepseek"])

        # Moving antigravity left skips the disabled codex and immediately swaps with claude
        strip.move_provider("antigravity", -1)
        self.assertEqual([c["id"] for c in strip.cells], ["antigravity", "claude", "deepseek"])

        # Move deepseek directly to first slot
        strip.move_provider_to("deepseek", 0)
        self.assertEqual([c["id"] for c in strip.cells], ["deepseek", "antigravity", "claude"])

        # Right-click menu on a cell exposes direct move actions
        menu = strip.build_menu(cell=strip.cells[1])
        texts = [a.text() for a in menu.actions()]
        self.assertTrue(any("左移" in t for t in texts))
        self.assertTrue(any("右移" in t for t in texts))
        menu.deleteLater()

        # Verify OverviewPage follows exact strip order & SettingsPage shows reorder rows
        class DummyHub(QObject):
            quota_changed = Signal()
            local_changed = Signal()
            remote_changed = Signal()
            quota = None
            local = {}
            quota_error = ""
            def source_text(self): return ""
            def error_short(self): return ""
            def windows(self): return []
            def window(self, _k): return None
            def stale_note(self): return ""
            def refresh_quota(self, force=False): pass

        class DummyCodex(QObject):
            quota_changed = Signal()
            status_changed = Signal()
            stats_changed = Signal()
            quota = None
            local = {}
            error = ""
            def quota_status(self): return ""
            def window(self, _k): return None

        class DummyPet:
            def __init__(self):
                self.settings = s
                self.codex = DummyCodex()
                self.codex_on = False
                self.ambient = type("A", (), {"cpu_percent": None})()
                self.providers = provs
                self.anim = Animator(ASSET_DIR, DEFAULT_ASSET_DIR)
                self.scale = 0.7
                self.pixel_sharp = True
                self.strip = strip
                self._available_update = None
                self._update_status_text = ""
                self._updater = None
                self._confs = []
            def provider_configs(self): return []
            def save_provider_configs(self, c): pass

        pet = DummyPet()
        panel = UsagePanel(DummyHub(), pet)
        panel.show()
        panel.show_overview()
        APP.processEvents()
        ordered_ids = [pid for pid, _p, _st in panel.overview_page._ordered_states()]
        self.assertEqual(ordered_ids, ["deepseek", "antigravity", "claude"])
        self.assertEqual(panel.overview_page.list_lay.count(), 3)

        panel.show_settings()
        APP.processEvents()
        self.assertFalse(panel.settings_page.strip_order_wrap.isHidden())
        self.assertEqual(panel.settings_page.strip_order_lay.count(), 3)

        pet.anim.release()
        panel.close()
        panel.deleteLater()
        strip.close()
        strip.deleteLater()
        APP.processEvents()

    def test_devices_page_inapp_pairing_and_save(self):
        from PySide6.QtCore import QObject, Signal
        from petapp.panel import DevicesPage

        saved = []

        class DummyHub(QObject):
            local = {}

        class DummyPet:
            sync = None
            sync_store = None
            codex = type("C", (), {"local": {}})()
            def sync_agent_config(self):
                return {}
            def sync_agent_status(self):
                return {"running": False, "state": "idle", "message": "未开启", "last_ok": 0.0}
            def configure_sync_agent(self, hub, secret, name="", enabled=True, send_titles=True):
                saved.append((hub, secret, name, enabled, send_titles))
                return True, f"已保存 {hub}"

        page = DevicesPage(DummyHub(), DummyPet())
        page.refresh()
        # Pasting pairing code into address field auto-splits hub and secret
        page.agent_hub_edit.setText("http://192.168.1.48:47900 | mySecret123")
        APP.processEvents()
        self.assertEqual(page.agent_hub_edit.text(), "http://192.168.1.48:47900")
        self.assertEqual(page.agent_secret_edit.text(), "mySecret123")

        page.agent_name_edit.setText("MacBook")
        page.agent_save_btn.click()
        APP.processEvents()
        self.assertEqual(saved, [("http://192.168.1.48:47900", "mySecret123", "MacBook", True, True)])

        page.deleteLater()
        APP.processEvents()

    def test_usage_panel_wide_compact_and_6_section_settings(self):
        from PySide6.QtCore import QObject, Signal
        from petapp.animator import Animator
        from petapp.common import ASSET_DIR, DEFAULT_ASSET_DIR
        from petapp.panel import UsagePanel

        class DummyHub(QObject):
            quota_changed = Signal()
            local_changed = Signal()
            remote_changed = Signal()
            quota = {}
            quota_error = ""
            local = {"ready": True, "today": {"cost": 1.2, "tokens": 50000}, "week": {"cost": 8.5, "tokens": 300000}}
            def source_text(self): return "官方"
            def error_short(self): return ""
            def refresh_quota(self, force=False): pass
            def window(self, _k): return None

        class DummyCodex(QObject):
            quota_changed = Signal()
            status_changed = Signal()
            stats_changed = Signal()
            quota = {}
            local = {"ready": True, "week": {"tokens": 120000}}
            error = ""
            def quota_status(self): return "正常"
            def refresh_quota(self, force=False): pass

        st = FakeSettings()
        hub = DummyHub()
        codex = DummyCodex()
        p_cl = Fixed("claude", "Claude", [{"key": "5h", "label": "5h", "used": 25, "frac": 0.75, "level": "good"}])
        p_cl.kind, p_cl.icon = "claude", "✳"
        p_ds = Fixed("deepseek", "DeepSeek", [{"key": "cny", "label": "余额", "balance": 10.0, "unit": "CNY", "frac": 0.5, "level": "good"}])
        p_ds.kind, p_ds.icon = "deepseek", "◆"
        provs = {"claude": p_cl, "deepseek": p_ds}
        strip = S.QuotaStrip(lambda: provs, st, fullscreen_check=lambda: None)
        strip.prefs.enabled = True
        previews = []

        class DummyPet:
            settings = st
            usage = hub
            codex_on = True
            providers = provs
            state = "thinking"
            base_state = "thinking"
            scale = 0.7
            pixel_sharp = True
            on_top = True
            bubble_on = True
            hud_on = True
            use_walk_art = True
            wander_on = True
            follow_on = False
            physics_on = True
            privacy = False
            quota_alerts_on = True
            ambient_on = True
            sit_reminder_on = True
            sound_on = False
            dnd = False
            focus_on = False
            focus_minutes = 25
            approvals_on = True
            fetch_quota_on = True
            cli_fallback_on = True
            approval_wait = 120
            idle_cleanup_min = 30
            boss_key = "Alt+Shift+P"
            dnd_key = "Alt+Shift+D"
            sync = None
            ambient = type("A", (), {"cpu_percent": 15.0})()
            def hotkey_status(self, kind):
                return {"spec": self.boss_key if kind == "boss" else self.dnd_key, "ok": True, "error": ""}
            def preview_state(self, name):
                previews.append(name)

        pet = DummyPet()
        pet.codex = codex
        pet.strip = strip
        pet.anim = Animator(ASSET_DIR, DEFAULT_ASSET_DIR, pixel_sharp=True, skin="default")

        panel = UsagePanel(hub, pet)
        panel.show()
        panel.show_settings()
        APP.processEvents()

        # Compact mode shows top pills and hides left sidebar
        panel.set_panel_mode("compact")
        panel.resize(360, 600)
        APP.processEvents()
        self.assertEqual(panel.panel_mode, "compact")
        self.assertFalse(panel.settings_page._wide)
        self.assertFalse(panel.settings_page.pill_wrap.isHidden())
        self.assertTrue(panel.settings_page.nav_side.isHidden())

        # Every single one of the 6 sections switches cleanly with zero horizontal overflow
        for key, _full, _short in panel.settings_page.SECTIONS:
            panel.settings_page.select_section(key)
            APP.processEvents()
            panel._sync_scroll_widths()
            APP.processEvents()
            sc = panel.settings_page.content_scroll
            self.assertLessEqual(sc.widget().width(), sc.viewport().width())

        # Wide mode switches to pinned left sidebar and 2-column Overview grid
        panel.set_panel_mode("wide")
        APP.processEvents()
        self.assertEqual(panel.panel_mode, "wide")
        self.assertGreaterEqual(panel.width(), 780)
        self.assertTrue(panel.settings_page._wide)
        self.assertFalse(panel.settings_page.nav_side.isHidden())
        self.assertTrue(panel.settings_page.pill_wrap.isHidden())

        panel.show_overview()
        APP.processEvents()
        self.assertTrue(panel.overview_page._wide)
        self.assertFalse(panel.overview_page.spend_box.isHidden())

        # Toggle back to compact restores compact mode cleanly
        panel.toggle_panel_mode()
        APP.processEvents()
        self.assertEqual(panel.panel_mode, "compact")
        self.assertFalse(panel.settings_page._wide)

        pet.anim.release()
        panel.close()
        panel.deleteLater()
        strip.close()
        strip.deleteLater()
        APP.processEvents()


if __name__ == "__main__":
    unittest.main()
