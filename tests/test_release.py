# -*- coding: utf-8 -*-
"""便携版打包脚本、CLI 分发器、frozen hooks 适配与主题/折叠组件测试。"""

import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

import build_release
import cli_entry
import install_hooks
from petapp import common


class CliEntryTests(unittest.TestCase):
    def test_help_and_unknown_command(self):
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = cli_entry.dispatch(["--help"])
        self.assertEqual(code, 0)
        self.assertIn("install-hooks", buf.getvalue())

        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            code = cli_entry.dispatch(["nope-cmd"])
        self.assertEqual(code, 2)
        self.assertIn("未知命令", err.getvalue())

    def test_statusline_formats_output_without_pet_running(self):
        payload = json.dumps({
            "model": {"display_name": "Claude Opus"},
            "context_window": {"used_percentage": 35.4},
            "rate_limits": {
                "five_hour": {"used_percentage": 22},
                "seven_day": {"used_percentage": 41},
            },
            "cost": {"total_cost_usd": 1.25},
        }).encode("utf-8")

        fake_in = mock.MagicMock()
        fake_in.buffer = io.BytesIO(payload)
        fake_out = mock.MagicMock()
        fake_out.buffer = io.BytesIO()

        with mock.patch("sys.stdin", fake_in), \
             mock.patch("sys.stdout", fake_out), \
             mock.patch("urllib.request.build_opener", side_effect=OSError("offline")):
            code = cli_entry.dispatch(["statusline", "47828"])

        self.assertEqual(code, 0)
        text = fake_out.buffer.getvalue().decode("utf-8")
        self.assertIn("Claude Opus", text)
        self.assertIn("上下文 35%", text)
        self.assertIn("5h 22%", text)
        self.assertIn("本周 41%", text)
        self.assertIn("$1.25", text)

    def test_remove_hooks_forwards_flag(self):
        seen = {}

        def fake_main():
            seen["argv"] = list(sys.argv)
            return 0

        with mock.patch.object(install_hooks, "main", side_effect=fake_main):
            code = cli_entry.dispatch(["remove-hooks", "--project"])
        self.assertEqual(code, 0)
        self.assertEqual(seen["argv"], ["install_hooks.py", "--remove", "--project"])


class PortableHooksTests(unittest.TestCase):
    def test_statusline_and_wake_prefer_bundled_exes_on_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            open(os.path.join(tmp, "claude-pet.exe"), "wb").close()
            open(os.path.join(tmp, "claude-pet-cli.exe"), "wb").close()
            with mock.patch.object(install_hooks, "APP_DIR", tmp), \
                 mock.patch.object(install_hooks, "is_windows", return_value=True):
                entry = install_hooks.statusline_entry(47828)
                self.assertIn("claude-pet-cli.exe", entry["command"])
                self.assertTrue(entry["command"].endswith(" statusline"))
                self.assertIn(install_hooks.MARKER, json.dumps(entry))

                entry_custom = install_hooks.statusline_entry(50000)
                self.assertTrue(entry_custom["command"].endswith(" statusline 50000"))

                wake_path = install_hooks.write_wake_script()
                self.assertTrue(os.path.isfile(wake_path))
                with open(wake_path, "r", encoding="utf-8") as fh:
                    vbs = fh.read()
                self.assertIn("claude-pet.exe", vbs)
                self.assertNotIn("main.py", vbs)


class BuildReleaseTests(unittest.TestCase):
    def test_stage_extras_and_build_zip_exclude_gifs(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = os.path.join(tmp, "dist", "claude-pet")
            os.makedirs(os.path.join(bundle, "assets"), exist_ok=True)
            # 模拟打包产物与意外残留的 gif
            for rel, content in (
                ("claude-pet.exe", b"MZ"),
                ("claude-pet-cli.exe", b"MZ"),
                (os.path.join("assets", "idle.gif"), b"GIF89a"),
            ):
                with open(os.path.join(bundle, rel), "wb") as fh:
                    fh.write(content)

            build_release.stage_extras(bundle)
            self.assertFalse(os.path.exists(os.path.join(bundle, "assets", "idle.gif")))
            self.assertTrue(os.path.isfile(os.path.join(bundle, "assets", "README.md")))
            self.assertTrue(os.path.isfile(os.path.join(bundle, "使用说明-便携版.txt")))
            self.assertTrue(os.path.isfile(os.path.join(bundle, "run.bat")))

            zip_path = os.path.join(tmp, "dist", "claude-pet-v4.2.0-win-x64.zip")
            out_zip, sha_path, digest = build_release.build_zip(bundle, zip_path)
            self.assertTrue(os.path.isfile(out_zip))
            self.assertTrue(os.path.isfile(sha_path))
            self.assertEqual(len(digest), 64)

            with zipfile.ZipFile(out_zip, "r") as zf:
                names = set(zf.namelist())
            self.assertIn("claude-pet/claude-pet.exe", names)
            self.assertIn("claude-pet/claude-pet-cli.exe", names)
            self.assertIn("claude-pet/assets/README.md", names)
            self.assertIn("claude-pet/使用说明-便携版.txt", names)
            self.assertFalse(any(n.lower().endswith(".gif") for n in names))


_APP = None


def _ensure_qapp():
    global _APP
    from PySide6.QtWidgets import QApplication
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
    return _APP


class ThemeAndUiTests(unittest.TestCase):
    def tearDown(self):
        common.set_theme("light")

    def test_theme_palette_and_qss_switch(self):
        from petapp import approval, panel

        common.set_theme("light")
        self.assertEqual(common.get_theme(), "light")
        self.assertEqual(common.palette()["bg"], common.THEMES["light"]["bg"])
        self.assertNotEqual(panel.panel_qss("light"), panel.panel_qss("dark"))
        self.assertNotEqual(approval.theme_qss("light"), approval.theme_qss("dark"))

        common.set_theme("dark")
        self.assertEqual(common.get_theme(), "dark")
        self.assertEqual(common.palette()["bg"], common.THEMES["dark"]["bg"])
        self.assertEqual(panel.panel_qss(), panel.panel_qss("dark"))
        self.assertEqual(approval.theme_qss(), approval.theme_qss("dark"))

        # 非法值回退到 light
        common.set_theme("invalid-name")
        self.assertEqual(common.get_theme(), "light")

    def test_collapsible_box_toggle(self):
        from PySide6.QtWidgets import QLabel
        from petapp.panel import CollapsibleBox

        app = _ensure_qapp()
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
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
