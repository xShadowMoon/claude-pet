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
            self.assertTrue(os.path.isfile(os.path.join(bundle, "assets", "default", "06_idle.gif")))
            self.assertTrue(os.path.isfile(os.path.join(bundle, "docs", "ASSET-PROMPTS.md")))
            self.assertTrue(os.path.isfile(os.path.join(bundle, "使用说明-便携版.txt")))
            self.assertTrue(os.path.isfile(os.path.join(bundle, "run.bat")))

            zip_path = os.path.join(tmp, "dist", "claude-pet-v0.4.3-win-x64.zip")
            out_zip, sha_path, digest = build_release.build_zip(bundle, zip_path)
            self.assertTrue(os.path.isfile(out_zip))
            self.assertTrue(os.path.isfile(sha_path))
            self.assertEqual(len(digest), 64)

            with zipfile.ZipFile(out_zip, "r") as zf:
                names = set(zf.namelist())
            self.assertIn("claude-pet/claude-pet.exe", names)
            self.assertIn("claude-pet/claude-pet-cli.exe", names)
            self.assertIn("claude-pet/assets/README.md", names)
            self.assertIn("claude-pet/assets/default/06_idle.gif", names)
            self.assertIn("claude-pet/docs/ASSET-PROMPTS.md", names)
            self.assertIn("claude-pet/使用说明-便携版.txt", names)
            # 顶层自定义 GIF 绝不被误打进发布包，只有内置 assets/default/*.gif
            top_gifs = [n for n in names if n.startswith("claude-pet/assets/") and n.count("/") == 2 and n.endswith(".gif")]
            self.assertEqual(top_gifs, [])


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


if __name__ == "__main__":
    unittest.main()
