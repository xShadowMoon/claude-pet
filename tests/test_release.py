# -*- coding: utf-8 -*-
"""便携版打包脚本、CLI 分发器、frozen hooks 适配与主题/折叠组件测试。"""

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

from petapp import cli_entry, common, install_hooks


def _load_build_release():
    path = os.path.join(common.APP_DIR, "packaging", "build_release.py")
    spec = importlib.util.spec_from_file_location("build_release", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


build_release = _load_build_release()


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
            self.assertTrue(os.path.isfile(os.path.join(bundle, "assets", "default", "06_idle.gif")))
            self.assertTrue(os.path.isfile(os.path.join(bundle, "assets", "default", "app.ico")))
            self.assertTrue(os.path.isfile(os.path.join(bundle, "docs", "ASSET-PROMPTS.md")))
            self.assertTrue(os.path.isfile(os.path.join(bundle, "使用说明-便携版.txt")))
            self.assertFalse(os.path.exists(os.path.join(bundle, "run.bat")))
            self.assertTrue(os.path.isfile(os.path.join(bundle, "tools", "run.bat")))
            self.assertTrue(os.path.isfile(os.path.join(bundle, "tools", "claude-pet-notify.cmd")))
            self.assertTrue(os.path.isfile(os.path.join(bundle, "README.md")))
            self.assertTrue(os.path.isfile(os.path.join(bundle, "README.zh-CN.md")))
            # Verify src/ layout root resolution
            self.assertTrue(os.path.isfile(os.path.join(common.APP_DIR, "pyproject.toml")))
            self.assertTrue(os.path.isdir(os.path.join(common.APP_DIR, "src", "petapp")))
            self.assertTrue(os.path.isdir(os.path.join(common.APP_DIR, "scripts")))
            self.assertTrue(os.path.isdir(os.path.join(common.APP_DIR, "packaging")))

            zip_path = os.path.join(tmp, "dist", "claude-pet-v0.4.8-win-x64.zip")
            out_zip, sha_path, digest = build_release.build_zip(bundle, zip_path)
            self.assertTrue(os.path.isfile(out_zip))
            self.assertTrue(os.path.isfile(sha_path))
            self.assertEqual(len(digest), 64)

            with zipfile.ZipFile(out_zip, "r") as zf:
                names = set(zf.namelist())
            self.assertIn("claude-pet/claude-pet.exe", names)
            self.assertIn("claude-pet/claude-pet-cli.exe", names)
            self.assertIn("claude-pet/tools/run.bat", names)
            self.assertIn("claude-pet/assets/README.md", names)
            self.assertIn("claude-pet/assets/default/06_idle.gif", names)
            self.assertIn("claude-pet/assets/default/app.ico", names)
            self.assertIn("claude-pet/assets/presets/cat/06_idle.gif", names)
            self.assertIn("claude-pet/assets/presets/bot/06_idle.gif", names)
            self.assertIn("claude-pet/docs/ASSET-PROMPTS.md", names)
            self.assertIn("claude-pet/使用说明-便携版.txt", names)
            # 顶层自定义 GIF 绝不被误打进发布包，只有内置 assets/default/*.gif
            top_gifs = [n for n in names if n.startswith("claude-pet/assets/") and n.count("/") == 2 and n.endswith(".gif")]
            self.assertEqual(top_gifs, [])


class BeginnerAndAssetRegressionTests(unittest.TestCase):
    def test_app_ico_header_and_idle_blink_frame_scale_parity(self):
        from PySide6.QtGui import QImageReader

        ico_path = os.path.join(common.DEFAULT_ASSET_DIR, "app.ico")
        self.assertTrue(os.path.isfile(ico_path))
        with open(ico_path, "rb") as fh:
            hdr = fh.read(6)
        self.assertEqual(hdr[:4], b"\x00\x00\x01\x00")

        gif_path = os.path.join(common.DEFAULT_ASSET_DIR, "06_idle.gif")
        reader = QImageReader(gif_path)
        bboxes = []
        while reader.canRead():
            img = reader.read()
            self.assertFalse(img.isNull())
            min_x, min_y = img.width(), img.height()
            max_x, max_y = -1, -1
            for y in range(img.height()):
                for x in range(img.width()):
                    if img.pixelColor(x, y).alpha() > 0:
                        if x < min_x: min_x = x
                        if y < min_y: min_y = y
                        if x > max_x: max_x = x
                        if y > max_y: max_y = y
            bboxes.append((max_x - min_x + 1, max_y - min_y + 1))
        self.assertGreaterEqual(len(bboxes), 4)
        ref_w, ref_h = bboxes[0]
        for fw, fh in bboxes[1:]:
            self.assertLessEqual(abs(fw - ref_w), 2, f"idle frame width jumped: {bboxes}")
            self.assertLessEqual(abs(fh - ref_h), 2, f"idle frame height jumped: {bboxes}")

    def test_builtin_presets_inno_setup_and_diagnostic_redaction(self):
        from petapp import animator, updater
        from petapp.window import Pet

        skins = animator.list_skins(common.ASSET_DIR, common.DEFAULT_ASSET_DIR)
        ids = {s["id"]: s for s in skins}
        self.assertIn("default", ids)
        self.assertIn("preset/cat", ids)
        self.assertIn("preset/bot", ids)
        self.assertEqual(ids["preset/cat"]["label"], "像素橘猫")
        self.assertEqual(ids["preset/bot"]["label"], "赛博小机")
        self.assertEqual(ids["preset/cat"]["count"], 9)
        self.assertEqual(ids["preset/bot"]["count"], 9)
        self.assertTrue(os.path.isfile(os.path.join(animator.skin_dir_for("preset/cat", common.ASSET_DIR), "06_idle.gif")))

        iss_path = os.path.join(common.APP_DIR, "packaging", "claude-pet.iss")
        self.assertTrue(os.path.isfile(iss_path))
        with open(iss_path, "rb") as fh:
            raw = fh.read()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "Inno Setup script should have UTF-8 BOM")
        text = raw.decode("utf-8-sig")
        self.assertIn("PrivilegesRequired=lowest", text)
        self.assertIn("app.ico", text)

        with tempfile.TemporaryDirectory() as tmp:
            ps = updater.write_windows_update_script(tmp, app_dir=tmp, pid=999999, updates_dir=tmp)
            with open(ps, "r", encoding="utf-8-sig") as fh:
                script = fh.read()
            self.assertIn("presets", script)
            self.assertIn("tools", script)

        sample = (
            "Authorization: Bearer ya29.supersecretvalue12345\n"
            "key=sk-ant-api03-abcdefgh123456\n"
            "token: secret_token_xyz987\n"
            "normal line: Claude Pet v0.5.0 OK"
        )
        red = Pet.redact_diagnostic_text(sample)
        self.assertNotIn("supersecretvalue12345", red)
        self.assertNotIn("abcdefgh123456", red)
        self.assertNotIn("secret_token_xyz987", red)
        self.assertIn("Claude Pet v0.5.0 OK", red)

    def test_in_app_hooks_api_and_detect_local_ai(self):
        from petapp import onboarding

        with tempfile.TemporaryDirectory() as tmp:
            claude_dir = os.path.join(tmp, ".claude")
            os.makedirs(claude_dir, exist_ok=True)
            settings_file = os.path.join(claude_dir, "settings.json")

            det0 = onboarding.detect_local_ai(home_dir=tmp, claude_settings_path=settings_file)
            self.assertTrue(det0["claude_installed"])
            self.assertFalse(det0["claude_connected"])
            self.assertFalse(det0["codex_installed"])
            self.assertFalse(det0["antigravity_detected"])

            ok, msg = install_hooks.install_hooks_api(port=47828, path=settings_file)
            self.assertTrue(ok, msg)
            self.assertTrue(install_hooks.is_hooks_installed(path=settings_file))
            st = install_hooks.hooks_status(path=settings_file)
            self.assertTrue(st["installed"])
            self.assertTrue(st["path_matches"])

            os.makedirs(os.path.join(tmp, ".codex"), exist_ok=True)
            os.makedirs(os.path.join(tmp, ".gemini", "antigravity"), exist_ok=True)
            det1 = onboarding.detect_local_ai(home_dir=tmp, claude_settings_path=settings_file)
            self.assertTrue(det1["claude_connected"])
            self.assertTrue(det1["codex_installed"])
            self.assertTrue(det1["antigravity_detected"])

            ok2, msg2 = install_hooks.remove_hooks_api(path=settings_file)
            self.assertTrue(ok2, msg2)
            self.assertFalse(install_hooks.is_hooks_installed(path=settings_file))


class SpriteSlicerTests(unittest.TestCase):
    def _make_green_sheet(self, cols, rows, cell=24):
        from petapp import sprite_slicer as S
        w, h = cols * cell, rows * cell
        img = S.RgbaImage(w, h)
        # 填充纯绿幕背景
        for p in range(w * h):
            i = p * 4
            img.data[i:i + 4] = bytes((0, 255, 0, 255))
        # 每格中间画一个小方块角色
        for r in range(rows):
            for c in range(cols):
                for y in range(r * cell + 5, (r + 1) * cell - 5):
                    for x in range(c * cell + 6, (c + 1) * cell - 6):
                        i = (y * w + x) * 4
                        img.data[i:i + 4] = bytes((120 + c * 20, 140, 220, 255))
        return img

    def test_chroma_removal_and_pure_python_gif89a(self):
        from petapp import sprite_slicer as S

        sheet = self._make_green_sheet(3, 3, cell=24)
        cells = S.slice_grid(sheet, 3, 3)
        self.assertEqual(len(cells), 9)
        for cell in cells:
            self.assertEqual((cell.width, cell.height), (12, 14))
            # 四角与边缘都不应残留绿幕
            self.assertEqual(cell.data[3], 255)

        frames = [S.normalize_sprite(cells[0], pixel_grid=32, out_size=64, offset_grid=(0, dy))
                  for dy in (0, -1)]
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "pure.gif")
            # 强制走纯 Python GIF89a 路径验证零 Pillow 也能写出合法 GIF89a
            real_import = __import__
            def block_pil(name, *args, **kwargs):
                if name == "PIL" or name.startswith("PIL."):
                    raise ImportError("no PIL")
                return real_import(name, *args, **kwargs)
            with mock.patch("builtins.__import__", side_effect=block_pil):
                S.save_animated_gif(frames, 120, out)
            with open(out, "rb") as fh:
                raw = fh.read()
            self.assertTrue(raw.startswith(b"GIF89a"))
            self.assertIn(b"NETSCAPE2.0", raw)
            self.assertTrue(raw.endswith(b"\x3b"))

    @staticmethod
    def _write_bmp24(img, path):
        import struct
        w, h = img.width, img.height
        row_pad = (4 - (w * 3) % 4) % 4
        stride = w * 3 + row_pad
        pixel_bytes = bytearray()
        d = img.data
        for y in range(h - 1, -1, -1):
            for x in range(w):
                i = (y * w + x) * 4
                pixel_bytes.extend((d[i + 2], d[i + 1], d[i]))
            pixel_bytes.extend(b"\x00" * row_pad)
        file_size = 14 + 40 + len(pixel_bytes)
        header = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, 54)
        dib = struct.pack("<IIIHHIIIIII", 40, w, h, 1, 24, 0, len(pixel_bytes), 2835, 2835, 0, 0)
        with open(path, "wb") as fh:
            fh.write(header + dib + pixel_bytes)

    def test_slice_sheet_to_assets_walk_layout(self):
        from petapp import sprite_slicer as S

        sheet = self._make_green_sheet(4, 1, cell=24)
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "walk.bmp")
            self._write_bmp24(sheet, src)
            out_dir = os.path.join(tmp, "out")
            written = S.slice_sheet_to_assets(src, out_dir, layout="auto", pixel_grid=32, out_size=64)
            self.assertEqual(written, ["08_walk_right.gif", "09_walk_left.gif"])
            for name in written:
                p = os.path.join(out_dir, name)
                self.assertTrue(os.path.isfile(p))
                with open(p, "rb") as fh:
                    raw = fh.read()
                self.assertTrue(raw.startswith(b"GIF89a"))
                self.assertGreater(len(raw), 100)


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


class UpdaterTests(unittest.TestCase):
    def test_parse_version_and_compare(self):
        from petapp import updater

        self.assertEqual(updater.parse_version("v0.4.4"), (0, 4, 4))
        self.assertEqual(updater.parse_version("0.10.0-beta"), (0, 10, 0))
        self.assertTrue(updater.is_newer("v0.4.5", "0.4.4"))
        self.assertTrue(updater.is_newer("v0.10.0", "0.4.9"))
        self.assertFalse(updater.is_newer("v0.4.4", "0.4.4"))
        self.assertFalse(updater.is_newer("v0.4.3", "0.4.4"))

    def test_check_latest_release_picks_highest_prerelease(self):
        from petapp import updater

        payload = json.dumps([
            {"tag_name": "v0.4.2", "draft": False, "prerelease": True, "assets": []},
            {
                "tag_name": "v0.5.0",
                "name": "Claude Pet v0.5.0",
                "body": "新功能",
                "html_url": "https://github.com/xShadowMoon/claude-pet/releases/tag/v0.5.0",
                "draft": False,
                "prerelease": True,
                "assets": [
                    {"name": "claude-pet-v0.5.0-win-x64.zip", "browser_download_url": "https://example.test/a.zip"},
                    {"name": "claude-pet-v0.5.0-win-x64.zip.sha256", "browser_download_url": "https://example.test/a.sha256"},
                ],
            },
            {"tag_name": "v9.9.9", "draft": True, "prerelease": False, "assets": []},
        ]).encode("utf-8")

        class FakeResp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return payload

        def fake_open(_req, timeout=10):
            return FakeResp()

        with mock.patch.object(updater, "make_url_opener", return_value=fake_open):
            info = updater.check_latest_release(current="0.4.4")

        self.assertTrue(info["has_update"])
        self.assertEqual(info["latest"], "0.5.0")
        self.assertEqual(info["zip_url"], "https://example.test/a.zip")
        self.assertEqual(info["sha256_url"], "https://example.test/a.sha256")

    def test_download_stage_sha256_and_script_preserves_user_data(self):
        import hashlib
        from petapp import updater

        with tempfile.TemporaryDirectory() as tmp:
            # 构造一个合法的便携版 ZIP 字节流
            zip_buf = io.BytesIO()
            with zipfile.ZipFile(zip_buf, "w") as zf:
                zf.writestr("claude-pet/claude-pet.exe", b"MZ-new")
                zf.writestr("claude-pet/assets/default/06_idle.gif", b"GIF89a")
            zip_bytes = zip_buf.getvalue()
            sha_bytes = f"{hashlib.sha256(zip_bytes).hexdigest()}  claude-pet-v0.5.0-win-x64.zip\n".encode("utf-8")

            class FakeStream:
                def __init__(self, data):
                    self._bio = io.BytesIO(data)
                    self.headers = {"Content-Length": str(len(data))}
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def read(self, n=-1): return self._bio.read(n)

            def fake_open(req, timeout=15):
                url = req.full_url if hasattr(req, "full_url") else str(req)
                return FakeStream(sha_bytes if url.endswith(".sha256") else zip_bytes)

            with mock.patch.object(updater, "make_url_opener", return_value=fake_open):
                stage_root, _ = updater.download_and_stage_zip(
                    "https://example.test/pkg.zip",
                    updates_dir=tmp,
                    sha256_url="https://example.test/pkg.zip.sha256",
                )
            self.assertTrue(os.path.isfile(os.path.join(stage_root, "claude-pet.exe")))

            # 篡改 SHA256 必须报错
            bad_sha = ("0" * 64 + "  pkg.zip\n").encode("utf-8")

            def fake_bad_open(req, timeout=15):
                return FakeStream(bad_sha if req.full_url.endswith(".sha256") else zip_bytes)

            with mock.patch.object(updater, "make_url_opener", return_value=fake_bad_open):
                with self.assertRaises(ValueError):
                    updater.download_and_stage_zip(
                        "https://example.test/pkg.zip",
                        updates_dir=tmp,
                        sha256_url="https://example.test/pkg.zip.sha256",
                    )

            script = updater.write_windows_update_script(stage_root, app_dir=tmp, pid=12345, updates_dir=tmp)
            self.assertTrue(script.endswith("apply_update.ps1"))
            with open(script, "rb") as fh:
                raw_script = fh.read()
            self.assertTrue(raw_script.startswith(b"\xef\xbb\xbf"))  # UTF-8 BOM for PowerShell 5.1
            cmd = raw_script.decode("utf-8-sig")
            self.assertIn("$TargetPid = 12345", cmd)
            self.assertIn("Wait-Unlocked", cmd)
            self.assertIn("Start-Sleep", cmd)
            self.assertIn("Start-Process -FilePath $exeDst -WorkingDirectory $Dst", cmd)
            self.assertIn("claude-pet.exe", cmd)
            self.assertIn("'default'", cmd)
            # 确认脚本不会镜像覆盖 data 或用户自定义顶层 assets / skins
            self.assertNotIn("Join-Path $Src 'data'", cmd)
            self.assertNotIn("Invoke-Robocopy (Join-Path $Src 'assets') (Join-Path $Dst 'assets')", cmd)
            # 在 Windows CI 上用真实 PowerShell 语法解析器校验零语法错误
            if sys.platform.startswith("win"):
                check_ps = (
                    "$e = $null; "
                    f"[System.Management.Automation.Language.Parser]::ParseFile('{script}', [ref]$null, [ref]$e) | Out-Null; "
                    "if ($e -and $e.Count -gt 0) { $e | ForEach-Object { Write-Error $_.Message }; exit 1 }"
                )
                res = subprocess.run(["powershell.exe", "-NoProfile", "-Command", check_ps],
                                     capture_output=True, text=True, timeout=15)
                self.assertEqual(res.returncode, 0, res.stderr)


class BehaviorAndMessageTests(unittest.TestCase):
    def test_state_gifs_and_clean_messages(self):
        from petapp import sessions, states

        # 查资料 / 告别不得误用打盹睡觉动画
        self.assertEqual(states.STATES["web"]["gif"], "07_shy.gif")
        self.assertEqual(states.STATES["bye"]["gif"], "03_happy.gif")

        # 清理命令前缀，直接突出真正运行的命令
        cleaned = sessions.clean_command(r'cd /d "C:\Users\me\repo" && C:\Python312\python.exe -m pytest tests/')
        self.assertEqual(cleaned, "python -m pytest tests/")

        kind, msg, _ = sessions.describe_tool("Bash", {"command": r'cd /repo && pytest -q'})
        self.assertEqual(kind, "running")
        self.assertIn("pytest -q", msg)
        self.assertNotIn("cd /repo", msg)

        # 回复摘要去掉代码块与 Markdown 符号
        reply = "```python\nprint(1)\n```\n## 修复完成\n已把 **DeepSeek** 币种排序逻辑修好，见 [deepseek.py](file:///a.py)。"
        summary = sessions.summarize_reply(reply, 46)
        self.assertNotIn("```", summary)
        self.assertNotIn("**", summary)
        self.assertIn("修复完成", summary)
        self.assertIn("DeepSeek", summary)

    def test_skin_clone_rename_and_replace_slot(self):
        from petapp import animator
        from petapp.common import DEFAULT_ASSET_DIR

        with tempfile.TemporaryDirectory() as tmp:
            sid = animator.clone_skin(tmp, DEFAULT_ASSET_DIR, "测试皮肤")
            self.assertEqual(sid, "skins/测试皮肤")
            self.assertTrue(os.path.isfile(os.path.join(tmp, "skins", "测试皮肤", "06_idle.gif")))

            sid2 = animator.rename_skin(tmp, sid, "新名字")
            self.assertEqual(sid2, "skins/新名字")
            self.assertTrue(os.path.isdir(os.path.join(tmp, "skins", "新名字")))

            # 用 BMP 静态图替换单个动作槽位，自动转为标准 GIF
            from petapp.sprite_slicer import RgbaImage
            img = RgbaImage(16, 16, bytes([240, 120, 160, 255] * 256))
            bmp_path = os.path.join(tmp, "custom.bmp")
            SpriteSlicerTests._write_bmp24(img, bmp_path)
            dst = animator.replace_skin_slot(os.path.join(tmp, "skins", "新名字"), "05_surprised.gif", bmp_path)
            self.assertTrue(os.path.isfile(dst))
            with open(dst, "rb") as fh:
                self.assertEqual(fh.read(6), b"GIF89a")


if __name__ == "__main__":
    unittest.main()
