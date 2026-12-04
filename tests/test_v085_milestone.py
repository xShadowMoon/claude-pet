# -*- coding: utf-8 -*-
"""v0.8.5 里程碑回归测试：3步引导、CSV/JSON/PNG报告、皮肤包导入导出、台词与静音时段、回滚更新与新热键。"""

import datetime
import hashlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from petapp import animator, common, dialogue, onboarding, reports, updater
from petapp.hotkeys import PET_HIDE_KEY_CHOICES, THEME_KEY_CHOICES, parse_shortcut
from petapp.panel import UsagePanel
from petapp.unified_stats import build_unified_stats


def _app():
    return QApplication.instance() or QApplication([])


class TestV085Milestone(unittest.TestCase):
    def setUp(self):
        _app()
        self._old_theme = common.get_theme()
        self._old_opacity = common.get_glass_opacity()

    def tearDown(self):
        common.set_glass_opacity(self._old_opacity)
        common.set_theme(self._old_theme)

    # 1. 3 步引导与全平台本地检测
    def test_onboarding_3step_wizard_and_multi_agent_detection(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            (home / ".claude").mkdir()
            (home / ".codex").mkdir()
            (home / ".gemini").mkdir()
            (home / ".cursor").mkdir()
            cp_dir = home / ".config" / "github-copilot"
            cp_dir.mkdir(parents=True)
            (cp_dir / "apps.json").write_text(json.dumps({"github.com": {"oauth_token": "ghu_demo"}}), encoding="utf-8")
            oc_dir = home / ".local" / "share" / "opencode"
            oc_dir.mkdir(parents=True)
            sqlite3.connect(str(oc_dir / "opencode.db")).close()

            det = onboarding.detect_local_ai(home_dir=td)
            self.assertTrue(det["claude_installed"])
            self.assertTrue(det["codex_installed"])
            self.assertTrue(det["gemini_cli_installed"])
            self.assertTrue(det["cursor_installed"])
            self.assertTrue(det["copilot_detected"])
            self.assertTrue(det["opencode_detected"])

            st = QSettings(os.path.join(td, "ob.ini"), QSettings.IniFormat)
            calls = []

            class _StubPet:
                settings = st
                skin = "default"
                codex_on = False
                strip = mock.Mock()
                _confs = []

                def provider_configs(self):
                    return list(self._confs)

                def save_provider_configs(self, c):
                    self._confs = list(c)

                def set_theme_mode(self, m):
                    calls.append(("theme", m))
                    common.set_theme(m)

                def set_skin(self, s):
                    calls.append(("skin", s))

                def connect_claude_hooks(self, quiet=False):
                    calls.append(("claude", quiet))
                    return True, "ok"

                def install_gemini_cli_hooks(self):
                    calls.append(("gemini_cli", True))
                    return True, "path"

                def install_cursor_hooks(self):
                    calls.append(("cursor", True))
                    return True, "path"

                def set_pet_only_hidden(self, hidden):
                    calls.append(("pet_only_hidden", hidden))

            pet = _StubPet()
            dlg = onboarding.WelcomeDialog(pet, detected=det)
            try:
                self.assertEqual(dlg.stack.count(), 3)
                self.assertEqual(dlg.stack.currentIndex(), 0)
                self.assertTrue(dlg.next_btn.isVisibleTo(dlg))
                self.assertFalse(dlg.start_btn.isVisibleTo(dlg))

                # Step 1: 主题与皮肤选择实时预览
                dlg._pick_theme("glass_dark")
                dlg._pick_skin("preset/cat")
                self.assertIn(("theme", "glass_dark"), calls)
                self.assertIn(("skin", "preset/cat"), calls)

                # Step 2 -> Step 3
                dlg.set_step(1)
                self.assertTrue(dlg.chk_copilot.isChecked())
                self.assertTrue(dlg.chk_cursor.isChecked())
                dlg.set_step(2)
                self.assertTrue(dlg.start_btn.isVisibleTo(dlg))
                dlg._pick_desktop_mode("strip_only")

                notes = dlg.apply_selections()
                self.assertTrue(any("Copilot" in n for n in notes))
                self.assertTrue(any("Cursor" in n for n in notes))
                self.assertIn(("pet_only_hidden", True), calls)
                self.assertTrue(st.value("onboarded_v1", False, type=bool))
            finally:
                dlg.close()

    # 2. CSV / JSON 导出与主题适配 PNG 分享卡片
    def test_reports_csv_json_and_png_share_card(self):
        today = datetime.date(2026, 12, 3)
        today_s = today.isoformat()
        c_local = {
            "ready": True, "at": 100.0,
            "r30": {
                "tokens": 640000, "cost": 4.25, "in": 40000, "out": 60000, "cr": 500000, "cw": 40000,
                "msgs": 52, "nsessions": 4,
                "models": [["claude-sonnet-4-6", 4.25, 640000, 52]],
                "projects": [["claude-pet", 4.25, 640000]],
                "sessions": [["s1", "发布 0.8.5", 2.5, 400000]],
            },
            "days": {today_s: {"tokens": 640000, "cost": 4.25, "in": 40000, "out": 60000, "cr": 500000, "cw": 40000, "msgs": 52}},
        }
        uni = build_unified_stats(claude_local=c_local, codex_local={"ready": True, "at": 1.0, "days": {}}, range_key="r30", today=today)

        with tempfile.TemporaryDirectory() as td:
            csv_p = reports.export_stats_csv(uni, os.path.join(td, "report.csv"), range_key="r30")
            raw_csv = Path(csv_p).read_bytes()
            self.assertTrue(raw_csv.startswith(b"\xef\xbb\xbf"), "CSV should include UTF-8 BOM for Excel")
            txt = raw_csv.decode("utf-8-sig")
            self.assertIn("claude-sonnet-4-6", txt)
            self.assertIn("640000", txt)

            json_p = reports.export_stats_json(uni, os.path.join(td, "report.json"), range_key="r30")
            parsed = json.loads(Path(json_p).read_text(encoding="utf-8"))
            self.assertEqual(parsed["kpis"]["tokens"], 640000)
            self.assertEqual(parsed["range"], "r30")

            for theme in ("light", "dark", "glass_dark", "glass_light"):
                img = reports.render_usage_report_image(uni, theme=theme, range_key="r30", pet_name="Hanaki")
                self.assertEqual((img.width(), img.height()), (760, 520))
                out_png = os.path.join(td, f"card_{theme}.png")
                self.assertTrue(img.save(out_png, "PNG"))
                self.assertGreater(os.path.getsize(out_png), 5000)

    # 3. 社区皮肤包 .petpkg / .zip 导入导出与 zip-slip 防护
    def test_skin_package_export_import_and_zipslip_guard(self):
        with tempfile.TemporaryDirectory() as td:
            pkg = os.path.join(td, "hanaki.petpkg")
            manifest = animator.export_skin_package("default", pkg, common.ASSET_DIR, common.DEFAULT_ASSET_DIR, author="tester")
            self.assertEqual(manifest["format"], "skin-pack-v1")
            self.assertGreaterEqual(len(manifest["files"]), 6)
            self.assertTrue(os.path.isfile(pkg))

            # 导入到临时 assets 目录
            dst_assets = os.path.join(td, "assets")
            res = animator.import_skin_package(pkg, dst_assets)
            self.assertTrue(res["skin_id"].startswith("skins/"))
            self.assertEqual(res["files"], len(manifest["files"]))
            imported_dir = animator.skin_dir_for(res["skin_id"], dst_assets, common.DEFAULT_ASSET_DIR)
            self.assertTrue(os.path.isfile(os.path.join(imported_dir, "06_idle.gif")))

            # 同名二次导入应自动生成不冲突名字
            res2 = animator.import_skin_package(pkg, dst_assets)
            self.assertNotEqual(res["skin_id"], res2["skin_id"])

            # 恶意 zip-slip 路径穿越必须拒绝
            bad_zip = os.path.join(td, "evil.zip")
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../escape.gif", b"GIF89a")
            with self.assertRaises(ValueError):
                animator.import_skin_package(bad_zip, dst_assets)

    # 4. 台词性格包 + 自定义 JSON + Quiet Hours 定时静音
    def test_dialogue_packs_and_quiet_hours(self):
        # default 严格保留原话
        self.assertEqual(dialogue.resolve_bubble("default", "done", "done", "搞定啦"), "搞定啦")
        # 傲娇 & 极简返回不同风格文案
        tsun = dialogue.resolve_bubble("tsundere", "done", "done", "搞定啦")
        mini = dialogue.resolve_bubble("minimal", "done", "done", "搞定啦")
        self.assertNotEqual(tsun, "搞定啦")
        self.assertNotEqual(mini, tsun)
        self.assertEqual(mini, "已完成")

        # 自定义台词包保存、模板导出与读取
        with tempfile.TemporaryDirectory() as td:
            tpl = dialogue.export_dialogue_template(os.path.join(td, "tpl.json"))
            tpl_data = json.loads(Path(tpl).read_text(encoding="utf-8"))
            self.assertIn("lines", tpl_data)
            custom_p = os.path.join(td, "custom.json")
            n = dialogue.save_custom_pack({"name": "赛博风", "lines": {"done": "任务交付成功 [OK]"}}, path=custom_p)
            self.assertEqual(n, 1)
            self.assertEqual(
                dialogue.resolve_bubble("custom", "done", "done", "搞定啦", custom_path=custom_p),
                "任务交付成功 [OK]",
            )

        # Quiet Hours 跨午夜与日间区间校验
        self.assertFalse(dialogue.is_in_quiet_hours(23, enabled=False, start_hour=23, end_hour=8))
        self.assertTrue(dialogue.is_in_quiet_hours(23, enabled=True, start_hour=23, end_hour=8))
        self.assertTrue(dialogue.is_in_quiet_hours(0, enabled=True, start_hour=23, end_hour=8))
        self.assertTrue(dialogue.is_in_quiet_hours(7, enabled=True, start_hour=23, end_hour=8))
        self.assertFalse(dialogue.is_in_quiet_hours(8, enabled=True, start_hour=23, end_hour=8))
        self.assertFalse(dialogue.is_in_quiet_hours(14, enabled=True, start_hour=23, end_hour=8))
        self.assertTrue(dialogue.is_in_quiet_hours(13, enabled=True, start_hour=13, end_hour=15))
        self.assertFalse(dialogue.is_in_quiet_hours(15, enabled=True, start_hour=13, end_hour=15))
        self.assertFalse(dialogue.is_in_quiet_hours(10, enabled=True, start_hour=10, end_hour=10))

    # 5. 自动更新 SHA256 严格清理 & 回滚保护脚本
    def test_updater_sha256_cleanup_and_rollback_script(self):
        with tempfile.TemporaryDirectory() as td:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("claude-pet/claude-pet.exe", b"MZ-test")
            zip_bytes = buf.getvalue()

            class _Resp:
                def __init__(self, data):
                    self._bio = io.BytesIO(data)
                    self.headers = {"Content-Length": str(len(data))}

                def read(self, n=-1):
                    return self._bio.read(n)

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            # SHA256 不匹配时必须报错并删除损坏的 release.zip
            with mock.patch("petapp.updater.make_url_opener", return_value=lambda req, timeout=60: _Resp(zip_bytes)):
                with mock.patch("petapp.updater._download_bytes", return_value=b"0" * 64 + b"  release.zip\n"):
                    with self.assertRaises(ValueError):
                        updater.download_and_stage_zip("https://example.com/a.zip", updates_dir=td, sha256_url="https://example.com/a.sha256")
            self.assertFalse(os.path.exists(os.path.join(td, "release.zip")))

            # 正确 SHA256 应顺利解压
            good_sha = hashlib.sha256(zip_bytes).hexdigest().encode("ascii") + b"  release.zip\n"
            with mock.patch("petapp.updater.make_url_opener", return_value=lambda req, timeout=60: _Resp(zip_bytes)):
                with mock.patch("petapp.updater._download_bytes", return_value=good_sha):
                    stage_root, _ = updater.download_and_stage_zip("https://example.com/a.zip", updates_dir=td, sha256_url="https://example.com/a.sha256")
            self.assertTrue(os.path.isfile(os.path.join(stage_root, "claude-pet.exe")))

            # 回滚脚本必须包含 Rollback 备份与 catch 回滚恢复
            ps1 = updater.write_windows_update_script(stage_root, app_dir=td, pid=12345, updates_dir=td)
            script_txt = Path(ps1).read_text(encoding="utf-8-sig")
            self.assertIn("$Rollback", script_txt)
            self.assertIn("Attempting automatic rollback", script_txt)

    # 6. 新快捷键选项 & Settings/Dashboard 零溢出 UI 回归
    def test_new_hotkeys_and_settings_dashboard_ui_layout(self):
        for spec, _ in PET_HIDE_KEY_CHOICES + THEME_KEY_CHOICES:
            if spec:
                self.assertIsNotNone(parse_shortcut(spec))

        import test_v080_features as t80
        provs = {
            "claude": t80._FakeProvider("claude", "claude", "Claude", "✳", windows=[{"label": "5h", "used": 25.0, "frac": 0.75, "level": "good"}]),
        }
        c_local = {"ready": True, "at": 1.0, "days": {}, "r30": {"tokens": 25000, "cost": 0.3}}
        with tempfile.TemporaryDirectory() as td:
            st = QSettings(os.path.join(td, "ui.ini"), QSettings.IniFormat)
            pet = t80._FakePet(st, provs)
            hub = t80._FakeHub(c_local)
            panel = UsagePanel(hub, pet)
            try:
                panel.show()
                for w in (360, 860):
                    panel.resize(w, 640)
                    panel.show_dashboard()
                    _app().processEvents()
                    self.assertFalse(panel.dashboard_page.export_csv_btn.isHidden())
                    self.assertFalse(panel.dashboard_page.export_json_btn.isHidden())
                    self.assertFalse(panel.dashboard_page.export_png_btn.isHidden())
                    sc_d = panel._scroll_areas[panel.page_keys.index(("dashboard", "dashboard"))]
                    self.assertLessEqual(sc_d.widget().width(), sc_d.viewport().width() + 2)

                    panel.show_settings()
                    for sec in ("look", "alerts", "system"):
                        panel.settings_page.select_section(sec)
                        _app().processEvents()
                        sc_s = panel.settings_page.content_scroll
                        self.assertLessEqual(sc_s.widget().width(), sc_s.viewport().width() + 2)
                self.assertEqual(panel.settings_page.dialogue_cb.count(), 4)
                self.assertGreaterEqual(panel.settings_page.pet_hide_key_cb.count(), 3)
                self.assertGreaterEqual(panel.settings_page.theme_key_cb.count(), 3)

                # 玻璃模式下主面板与审批卡外边距必须归零，防止 Windows Acrylic 在卡片外侧漏出一圈磨砂边框
                from petapp.approval import ApprovalCard
                card = ApprovalCard()
                try:
                    for gt in ("glass_dark", "glass_light"):
                        common.set_theme(gt)
                        panel.apply_theme(gt)
                        card.apply_theme(gt)
                        _app().processEvents()
                        m_p = panel._outer_lay.contentsMargins()
                        m_c = card._outer_lay.contentsMargins()
                        self.assertEqual((m_p.left(), m_p.top(), m_p.right(), m_p.bottom()), (0, 0, 0, 0))
                        self.assertEqual((m_c.left(), m_c.top(), m_c.right(), m_c.bottom()), (0, 0, 0, 0))
                        self.assertEqual(panel.card.geometry(), panel.rect())

                    common.set_theme("light")
                    panel.apply_theme("light")
                    card.apply_theme("light")
                    _app().processEvents()
                    m_p2 = panel._outer_lay.contentsMargins()
                    m_c2 = card._outer_lay.contentsMargins()
                    self.assertEqual((m_p2.left(), m_p2.top(), m_p2.right(), m_p2.bottom()), (14, 14, 14, 14))
                    self.assertEqual((m_c2.left(), m_c2.top(), m_c2.right(), m_c2.bottom()), (10, 10, 10, 12))
                finally:
                    card.close()
            finally:
                pet.anim.release()
                panel.close()

    def test_v087_brand_icons_flat_strip_and_weekly_dual_ring(self):
        import time
        from petapp import brand_icons, strip as S

        # 1. 所有主流平台与自定义名称都能解析到正确的官方品牌键并加载真实官方 PNG（含深浅色适配）
        for kind, name, expected in [
            ("claude", "Claude", "claude"),
            ("codex", "Codex", "codex"),
            ("antigravity", "Gemini (AG)", "gemini"),
            ("gemini_cli", "Gemini CLI", "gemini"),
            ("deepseek", "DeepSeek", "deepseek"),
            ("copilot", "GitHub Copilot", "copilot"),
            ("agent:cursor", "Cursor", "cursor"),
            ("agent:opencode", "OpenCode", "opencode"),
            ("agent:cline", "Cline / Roo", "cline"),
            ("custom", "OpenRouter", "openrouter"),
            ("custom", "Kimi Moonshot", "kimi"),
            ("custom", "硅基流动", "siliconflow"),
            ("custom", "智谱 GLM", "zhipu"),
            ("custom", "MiniMax", "minimax"),
            ("custom", "My API", "custom"),
        ]:
            self.assertEqual(brand_icons.resolve_brand_key(kind, name), expected)
            if expected != "custom":
                self.assertIsNotNone(brand_icons._load_official_pixmap(expected, dark=False))
                self.assertIsNotNone(brand_icons._load_official_pixmap(expected, dark=True))
            pm_l = brand_icons.brand_pixmap(kind, 18, name=name, dark=False)
            pm_d = brand_icons.brand_pixmap(kind, 18, name=name, dark=True)
            self.assertFalse(pm_l.isNull())
            self.assertFalse(pm_d.isNull())
            self.assertEqual(pm_l.width(), 36)  # 2x supersampled
            ic = brand_icons.brand_qicon(kind, 16, name=name)
            self.assertFalse(ic.isNull())

        # 1b. 模拟旧版自更新未拷贝 assets/brands/ 目录：依然能从内嵌 brand_icons_data 加载全部真实官方图标，绝不回退成菱形
        with tempfile.TemporaryDirectory() as empty_dir:
            orig_dir_fn = brand_icons._brands_dir
            orig_raw = dict(brand_icons._RAW_CACHE)
            try:
                brand_icons._brands_dir = lambda: empty_dir
                brand_icons._RAW_CACHE.clear()
                for bk in ("claude", "codex", "gemini", "deepseek", "copilot", "cursor", "opencode", "cline", "openrouter", "kimi"):
                    pm_d = brand_icons._load_official_pixmap(bk, dark=True)
                    pm_l = brand_icons._load_official_pixmap(bk, dark=False)
                    self.assertIsNotNone(pm_d, f"Embedded dark icon missing for {bk}")
                    self.assertIsNotNone(pm_l, f"Embedded light icon missing for {bk}")
                    self.assertEqual(pm_d.width(), 128)
            finally:
                brand_icons._brands_dir = orig_dir_fn
                brand_icons._RAW_CACHE.clear()
                brand_icons._RAW_CACHE.update(orig_raw)

        # 1c. 校验自更新脚本同步 assets\brands
        from petapp import updater
        with tempfile.TemporaryDirectory() as tmp_upd:
            ps1 = updater.write_windows_update_script(tmp_upd, app_dir=tmp_upd, pid=99999, updates_dir=tmp_upd)
            with open(ps1, "r", encoding="utf-8") as fh:
                txt = fh.read()
            self.assertIn("brands", txt)

        # 2. 顶部额度条支持小 / 中 / 大 3 档尺寸（默认小档 26px 扁平）
        self.assertEqual(S.SIZE_PRESETS["sm"]["h"], 26)
        self.assertEqual(S.SIZE_PRESETS["md"]["h"], 34)
        self.assertEqual(S.SIZE_PRESETS["lg"]["h"], 42)
        self.assertLessEqual(S.COLLAPSED_H, 28)
        self.assertLessEqual(S.CLASSIC_H, 24)

        # 3. cell_model 自动提取第二窗口（本周额度）供下半圆弧与周余量显示
        now = time.time()
        st = {
            "id": "claude", "kind": "claude", "name": "Claude", "icon": "✳",
            "available": True, "age": 5, "error": "",
            "windows": [
                {"key": "five_hour", "label": "5小时", "used": 16.0, "frac": 0.84, "level": "good", "resets_at": now + 3600},
                {"key": "seven_day", "label": "本周", "used": 38.0, "frac": 0.62, "level": "good", "resets_at": now + 200000},
            ],
        }
        cell = S.cell_model(st, now=now)
        self.assertAlmostEqual(cell["frac"], 0.84, places=2)
        self.assertAlmostEqual(cell["week_frac"], 0.62, places=2)
        self.assertEqual(cell["week_short_value"], "62%")

        # 4. 实际渲染顶部条（小/中/大 3 档切换与持久化）+ 上下半圆双弧 + 官方图标无异常
        class _P:
            def __init__(self, state_dict):
                self._s = state_dict
                self.pid = state_dict["id"]
                self.kind = state_dict["kind"]
                self.name = state_dict["name"]
                self.icon = state_dict["icon"]
            def state(self, _now=None):
                return self._s

        ds_st = {
            "id": "deepseek", "kind": "deepseek", "name": "DeepSeek", "icon": "◆",
            "available": True, "age": 5, "error": "",
            "windows": [{"key": "balance", "label": "余额", "balance": 50.0, "unit": "CNY", "frac": None, "level": "good"}],
        }
        provs = {"claude": _P(st), "deepseek": _P(ds_st)}
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(os.path.join(tmp, "s.ini"), QSettings.IniFormat)
            settings.setValue("strip_style", "ring")
            settings.setValue("strip_dock", "top")
            qs = S.QuotaStrip(lambda: provs, settings, fullscreen_check=lambda: False)
            try:
                self.assertEqual(qs.height(), 26)
                for sz_key, exp_h in (("md", 34), ("lg", 42), ("sm", 26)):
                    qs.set_size(sz_key)
                    _app().processEvents()
                    self.assertEqual(qs.height(), exp_h)
                    self.assertEqual(settings.value("strip_size"), sz_key)
                    self.assertFalse(qs.grab().isNull())
                # 5. 上下半圆在健康状态下统一为同品牌色，仅低额时独立预警
                self.assertEqual(S.QuotaStrip._week_ring_rgb(cell), common.provider_rgb("claude"))
                warn_cell = dict(cell, week_level="warn")
                self.assertEqual(S.QuotaStrip._week_ring_rgb(warn_cell), common.WARN)
            finally:
                qs.close()

        # 6. 玻璃不透明度支持 5%~95%（超通透模式 alpha 显著低于旧版下限）
        self.assertEqual(common.GLASS_OPACITY_MIN, 5)
        self.assertEqual(common.GLASS_OPACITY_MAX, 95)
        old_op = common.get_glass_opacity()
        try:
            self.assertEqual(common.set_glass_opacity(5), 5)
            self.assertLessEqual(common.glass_card_alpha("glass_dark"), 20)
            self.assertEqual(common.set_glass_opacity(95), 95)
            self.assertGreaterEqual(common.glass_card_alpha("glass_dark"), 235)
        finally:
            common.set_glass_opacity(old_op)

        # 7. 宽窗响应式 2 列 Bento 布局（QuotaPage / CodexPage）
        from petapp.panel import QuotaPage
        qp = QuotaPage(None, None)
        try:
            qp.set_wide(True)
            self.assertEqual(qp.top_grid.columnStretch(0), 1)
            self.assertEqual(qp.top_grid.columnStretch(1), 1)
            qp.set_wide(False)
            self.assertEqual(qp.top_grid.columnStretch(1), 0)
        finally:
            qp.close()


if __name__ == "__main__":
    unittest.main()
