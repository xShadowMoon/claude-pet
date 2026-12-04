# -*- coding: utf-8 -*-
"""验证密钥覆盖修复、PollingProvider 立即重验、统一 AI 平台总开关、简化自定义接口与清晰导航。"""

import io
import json
import os
import threading
import time
import unittest
import urllib.error

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QLineEdit

from petapp import providers as P
from petapp.animator import Animator
from petapp.common import ASSET_DIR, DEFAULT_ASSET_DIR, set_theme
from petapp.panel import ProvidersPage, UsagePanel
from petapp.providers import custom, deepseek
from petapp.secret_store import MemoryStore, SecretStore

APP = QApplication.instance() or QApplication([])


class FakeSettings:
    def __init__(self, **kw):
        self.d = dict(kw)

    def value(self, key, default=None, type=None):
        return self.d.get(key, default)

    def setValue(self, key, val):
        self.d[key] = val


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FlakyPrimaryStore:
    """模拟 Windows 凭据管理器写入失败场景：旧错误密钥留在主库里，第二次 set 返回 False。"""

    def __init__(self):
        self.data = {}
        self.fail_writes = False

    def get(self, name):
        return self.data.get(name)

    def set(self, name, value):
        if self.fail_writes:
            return False
        self.data[name] = value
        return True

    def remove(self, name):
        self.data.pop(name, None)
        return True


class KeyAndPollingFixTests(unittest.TestCase):
    def test_clean_and_mask_api_key(self):
        self.assertEqual(P.clean_api_key("  Bearer sk-abc123456789  \n"), "sk-abc123456789")
        self.assertEqual(P.clean_api_key('"Authorization: Bearer sk-xyz987654321"'), "sk-xyz987654321")
        self.assertEqual(P.clean_api_key("  'sk-12 34\t56'  "), "sk-123456")
        self.assertEqual(P.mask_api_key("sk-abcdef123456"), "sk-ab…3456")
        self.assertNotIn("abcdef", P.mask_api_key("sk-abcdef123456"))

    def test_secret_store_overwrite_not_shadowed_by_failed_primary(self):
        primary = FlakyPrimaryStore()
        fallback = MemoryStore()
        store = SecretStore(primary=primary, fallback=fallback)

        self.assertEqual(store.set("deepseek_api_key", "sk-wrong-old"), "cred")
        self.assertEqual(store.get("deepseek_api_key"), "sk-wrong-old")

        # 主凭据库覆盖写入失败时，必须清掉旧值并回落到 fallback，不能继续返回旧错密钥
        primary.fail_writes = True
        self.assertEqual(store.set("deepseek_api_key", "sk-fixed-new"), "file")
        self.assertEqual(store.get("deepseek_api_key"), "sk-fixed-new")
        self.assertIsNone(primary.get("deepseek_api_key"))

    def test_polling_provider_recovers_immediately_after_401_key_update(self):
        sec = SecretStore(primary=False, fallback=MemoryStore())
        sec.set(deepseek.SECRET_NAME, "sk-wrong")
        ok_payload = {
            "is_available": True,
            "balance_infos": [{"currency": "CNY", "total_balance": "42.50", "granted_balance": "0", "topped_up_balance": "42.50"}],
        }
        hit_ok = threading.Event()

        def opener(req, timeout=0):
            auth = req.get_header("Authorization") or ""
            if auth == "Bearer sk-good-key":
                hit_ok.set()
                return Resp(json.dumps(ok_payload).encode("utf-8"))
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

        p = deepseek.DeepSeekProvider(sec, opener=opener)
        p.start()
        try:
            # 等待首次 401 完成
            deadline = time.time() + 3.0
            while time.time() < deadline and p.state()["error_kind"] != "key":
                time.sleep(0.02)
            self.assertEqual(p.state()["error_kind"], "key")

            # 覆盖为正确密钥（甚至带了 Bearer 前缀与换行），立即强制刷新，不应卡 600 秒
            sec.set(deepseek.SECRET_NAME, "Bearer sk-good-key\n")
            p.refresh(force=True)
            self.assertTrue(hit_ok.wait(2.5), "更新正确密钥后后台线程未立即重新拉取")

            deadline = time.time() + 2.0
            while time.time() < deadline and not p.state()["ok"]:
                time.sleep(0.02)
            st = p.state()
            self.assertTrue(st["ok"])
            self.assertEqual(st["windows"][0]["balance"], 42.5)
        finally:
            p.stop()

    def test_custom_bearer_key_extract_and_apply(self):
        self.assertEqual(custom.extract_bearer_key("Authorization: Bearer sk-or-..."), "")
        self.assertEqual(custom.extract_bearer_key("Authorization: Bearer 你的访问令牌"), "")
        self.assertEqual(custom.extract_bearer_key("Authorization: Bearer sk-real-999"), "sk-real-999")

        merged = custom.apply_bearer_key("Authorization: Bearer sk-...\nX-Org: demo", "Bearer sk-new-key ")
        self.assertEqual(merged["Authorization"], "Bearer sk-new-key")
        self.assertEqual(merged["X-Org"], "demo")


class ProvidersUXTests(unittest.TestCase):
    def _make_env(self):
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
            enabled = True
            def window(self, k): return None
            def quota_status(self): return ""
            def refresh_quota(self, force=False): pass

        class DummyTracker:
            sessions = {}
            def ordered(self): return []

        class MutableProv(P.Provider):
            def __init__(self, pid, name, kind, icon):
                super().__init__(pid, name)
                self.kind, self.icon, self.panel = kind, icon, "providers"
                self.wins = []
                self.err = "key"
                self.err_text = "接口说密钥不对（401）"
                self.refreshed = 0
                self.account_email = ""
                self.account_plan = ""
                self.last_source = "本机"

            def snapshot(self, now):
                return self.wins, (now if self.wins else None), self.err, self.err_text

            def refresh(self, force=False):
                self.refreshed += 1
                if force:
                    self.err = "wait"
                    self.err_text = "正在验证…"
                    self.changed.emit()

        class DummyPet:
            def __init__(self):
                self.settings = FakeSettings()
                self.secrets = SecretStore(primary=False, fallback=MemoryStore())
                self.codex = DummyCodex()
                self.codex_on = False
                self.tracker = DummyTracker()
                self.ambient = type("A", (), {"cpu_percent": 12.0})()
                self.anim = Animator(ASSET_DIR, DEFAULT_ASSET_DIR)
                self.scale = 0.7
                self.pixel_sharp = True
                self.strip = None
                self.sync = None
                self.sync_store = None
                self.widgets = {}
                self.stats = {}
                self._available_update = None
                self._update_status_text = ""
                self._updater = None
                self.ds_prov = MutableProv("deepseek", "DeepSeek", "deepseek", "◆")
                self.ag_prov = MutableProv("antigravity", "Gemini (AG)", "antigravity", "✦")
                self.ag_prov.err = ""
                self.ag_prov.wins = [{"key": "g5", "label": "Gemini", "used": 20.0, "frac": 0.8, "level": "good"}]
                self.providers = {"deepseek": self.ds_prov}
                self._confs = [{"id": "claude", "kind": "claude"}, {"id": "codex", "kind": "codex"},
                               {"id": "deepseek", "kind": "deepseek"}]

            def provider_configs(self):
                return list(self._confs)

            def save_provider_configs(self, conf):
                self._confs = list(conf)
                new_provs = {}
                for c in self._confs:
                    if c["kind"] == "deepseek":
                        new_provs["deepseek"] = self.ds_prov
                    elif c["kind"] == "antigravity":
                        new_provs["antigravity"] = self.ag_prov
                    elif c["kind"] == "custom":
                        cp = MutableProv(c["id"], c.get("name", c["id"]), "custom", "▣")
                        cp.err = ""
                        cp.wins = [{"key": "v", "label": "余额", "balance": 10.0, "unit": "USD", "frac": 0.5, "level": "good"}]
                        new_provs[c["id"]] = cp
                self.providers = new_provs
                if hasattr(self, "panel") and self.panel is not None:
                    self.panel.bind_providers()

            def _toggle(self, attr, key, on):
                setattr(self, attr, bool(on))

        pet = DummyPet()
        hub = DummyHub()
        panel = UsagePanel(hub, pet)
        pet.panel = panel
        return pet, panel

    def test_deepseek_overwrite_focus_disable_and_custom_key_form(self):
        pet, panel = self._make_env()
        try:
            panel.resize(360, 640)
            panel.show()
            APP.processEvents()

            # 1. 顶部导航为清晰中文标签，主题图标不再与 Gemini ✦ 撞车
            self.assertEqual(panel.overview_button.text(), "总览")
            self.assertEqual(panel.dashboard_button.text(), "统计")
            self.assertEqual(panel.system_button.text(), "电脑")
            self.assertEqual(panel.devices_button.text(), "同步")
            self.assertNotIn("✦", {panel._theme_glyph(t) for t in ("light", "dark", "glass_dark", "glass_light")})

            # 2. 进入 DeepSeek 聚焦视图：401 报错自动展开密钥输入框
            panel.show_providers("deepseek")
            APP.processEvents()
            pp = panel.providers_page
            self.assertTrue(pp.ds_box._expanded)
            self.assertTrue(pp.master_box.isHidden())

            # 空提交给出明确提示，不静默无响应
            pp.ds_key.setText("   ")
            pp._save_key()
            self.assertFalse(pp.ds_msg.isHidden())
            self.assertIn("请先粘贴", pp.ds_msg.text())

            # 切换明文预览
            pp.ds_eye_btn.setChecked(True)
            self.assertEqual(pp.ds_key.echoMode(), QLineEdit.Normal)
            pp.ds_eye_btn.setChecked(False)
            self.assertEqual(pp.ds_key.echoMode(), QLineEdit.Password)

            # 粘贴带 Bearer 与引号的正确密钥 -> 清理保存、脱敏展示、触发立即刷新并显示验证成功
            pp.ds_key.setText(' "Bearer sk-valid-99887766" ')
            pp._save_key()
            self.assertEqual(pet.secrets.get(deepseek.SECRET_NAME), "sk-valid-99887766")
            self.assertEqual(pp.ds_key.text(), "")
            self.assertIn("sk-va…7766", pp.ds_where.text())
            self.assertGreaterEqual(pet.ds_prov.refreshed, 1)

            pet.ds_prov.err = ""
            pet.ds_prov.wins = [{"key": "cny", "label": "余额", "balance": 88.0, "unit": "CNY", "frac": 0.9, "level": "good"}]
            pp.refresh()
            self.assertIn("验证通过", pp.ds_msg.text())

            # 3. 聚焦态停用 DeepSeek -> 平滑退回总开关视图且不留脏聚焦
            pp.ds_on.setChecked(False)
            APP.processEvents()
            self.assertEqual(pp._focus, "")
            self.assertEqual(panel._provider_pid, "")
            self.assertFalse(pp.master_box.isHidden())

            # 4. 统一总开关里一键启用 Codex 和 Gemini
            pp.codex_on.setChecked(True)
            pp.ag_on.setChecked(True)
            APP.processEvents()
            self.assertTrue(pet.codex_on)
            self.assertTrue(any(c["kind"] == "antigravity" for c in pet._confs))

            # 5. 简化自定义接口表单：选预设自动折叠高级参数 + 独立密钥框自动注入 Authorization Header
            idx = pp.cu_preset.findData("siliconflow")
            pp.cu_preset.setCurrentIndex(idx)
            APP.processEvents()
            self.assertFalse(pp.cu_adv_box._expanded)
            pp.cu_key.setText("Bearer sk-sf-12345678")
            pp._add_custom()
            APP.processEvents()
            cid = next(c["id"] for c in pet._confs if c["kind"] == "custom")
            saved_sec = pet.secrets.get_json("custom_" + cid)
            self.assertEqual(saved_sec["headers"]["Authorization"], "Bearer sk-sf-12345678")

            # 编辑时自动把密钥回填进独立密钥框
            pp._edit_custom(cid)
            self.assertEqual(pp.cu_key.text(), "sk-sf-12345678")
            pp._cancel_edit_custom()

            # 6. 360px 窄屏四主题下总开关页零水平溢出
            for theme in ("light", "dark", "glass_dark", "glass_light"):
                set_theme(theme)
                panel.apply_theme(theme)
                APP.processEvents()
                sc = panel._scroll_areas[panel.page_keys.index(("providers", "providers"))]
                self.assertLessEqual(sc.widget().width(), sc.viewport().width())
        finally:
            set_theme("light")
            pet.anim.release()
            panel.close()
            panel.deleteLater()
            APP.processEvents()


if __name__ == "__main__":
    unittest.main()
