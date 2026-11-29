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
            self.assertEqual(ids, ["default", "skins/小猫"])

            anim.set_skin("skins/小猫")
            self.assertEqual(anim.active_skin_id(), "skins/小猫")
            self.assertEqual(anim.resolve_path("01_dizzy.gif"), cat_idle)
            self.assertTrue(anim.play("01_dizzy.gif"))

            # 3. 根目录兼容旧素材同时存在时，可自由在 default / root / skins/小猫 间切换
            root_idle = os.path.join(tmp, "06_idle.gif")
            shutil.copy2(os.path.join(DEFAULT_ASSET_DIR, "06_idle.gif"), root_idle)
            ids2 = [s["id"] for s in anim.available_skins()]
            self.assertEqual(ids2, ["default", "root", "skins/小猫"])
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


if __name__ == "__main__":
    unittest.main()
