# -*- coding: utf-8 -*-
"""构建 Windows 免安装便携版 ZIP 包（dist/claude-pet-win-x64.zip）。

用法：
    python build_release.py                    # 完整打包并生成 ZIP + SHA256
    python build_release.py --version v4.2.0   # 输出带版本号的压缩包
    python build_release.py --skip-pyinstaller # 仅基于已有 dist/claude-pet 组装并打包 ZIP
"""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST_DIR = os.path.join(ROOT, "dist")
BUNDLE_DIR = os.path.join(DIST_DIR, "claude-pet")

# Launcher and hook scripts staged from scripts/ into tools/ inside the portable ZIP
SCRIPT_FILES = [
    "run.bat",
    "run-debug.bat",
    "install-hooks.bat",
    "remove-hooks.bat",
    "pet.bat",
    "check.bat",
    "agent.bat",
    "claude-pet-notify.cmd",
    "claude-pet-ask.cmd",
]

# Top-level documentation staged from repo root
DOC_FILES = [
    "README.md",
    "README.zh-CN.md",
    "CREDITS.md",
]

QUICKSTART_TEXT = """\
Claude + Codex + Antigravity 桌宠（Windows 免安装便携版）
========================================================

本便携版已内置运行环境与原创像素风默认角色，无需安装 Python，解压即用！

怎么开始（就一步）：
1. 直接双击 claude-pet.exe 启动桌宠。
2. 首次启动会自动弹出引导卡片，帮你自动检测并一键接入本机的 Claude Code / Codex / Antigravity。

常用玩法：
- 单击桌宠：打开简洁用量看板与设置页（⚙）。
- 自定义皮肤：在 ⚙ 设置 → 🎨 外观与皮肤 中，点击任意动作图即可直接替换，也可导入 3x3 精灵表（提示词见 docs\\ASSET-PROMPTS.md）。
- 在线更新：有新版本时 ⚙ 会自动亮起提示，点击即可一键更新并保留 data\\ 与自定义皮肤。

高级命令行工具（都在 tools\\ 文件夹里）：
- tools\\run-debug.bat      带控制台窗口启动，方便排查日志
- tools\\check.bat          命令行自检环境、素材、hooks 与端口
- tools\\install-hooks.bat  命令行安装 Claude Code hooks（应用内也可一键连接）
- tools\\remove-hooks.bat   卸载本桌宠写入的 Claude Code hooks
- tools\\pet.bat            命令行遥控桌宠（如：pet.bat focus / pet.bat slice 精灵表.png）
- tools\\agent.bat          在另一台电脑上运行，向主电脑同步用量

提示：
- 解压后的整个文件夹可以随意移动；移动路径后请在设置页重新点一次「连接 Claude Code」。
- 所有本地数据、缓存与自定义皮肤保存在 data\\ 与 assets\\skins\\ 中。
"""


def stage_extras(bundle_dir, root=ROOT):
    """把辅助脚本（放进 tools/）、文档、内置像素角色（assets/default/）与使用说明复制到打包目录。"""
    os.makedirs(bundle_dir, exist_ok=True)
    tools_dst = os.path.join(bundle_dir, "tools")
    os.makedirs(tools_dst, exist_ok=True)
    for rel in SCRIPT_FILES:
        src = os.path.join(root, "scripts", rel)
        if not os.path.isfile(src):
            src = os.path.join(root, rel)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(tools_dst, rel))
    for rel in DOC_FILES:
        src = os.path.join(root, rel)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(bundle_dir, rel))

    # 复制 AI 像素风提示词指南
    prompts_src = os.path.join(root, "docs", "ASSET-PROMPTS.md")
    if os.path.isfile(prompts_src):
        docs_dst = os.path.join(bundle_dir, "docs")
        os.makedirs(docs_dst, exist_ok=True)
        shutil.copy2(prompts_src, os.path.join(docs_dst, "ASSET-PROMPTS.md"))

    # 顶层 assets/ 只放 README.md（不把本机临时测试的第三方外部 GIF 打进去），
    # 仅打包内置原创默认角色 assets/default/*.gif 与应用图标 app.ico
    assets_dst = os.path.join(bundle_dir, "assets")
    os.makedirs(assets_dst, exist_ok=True)
    for existing in os.listdir(assets_dst):
        full = os.path.join(assets_dst, existing)
        if os.path.isfile(full) and existing.lower().endswith((".gif", ".png", ".webp")):
            os.remove(full)
    assets_readme = os.path.join(root, "assets", "README.md")
    if os.path.isfile(assets_readme):
        shutil.copy2(assets_readme, os.path.join(assets_dst, "README.md"))

    default_src = os.path.join(root, "assets", "default")
    if os.path.isdir(default_src):
        default_dst = os.path.join(assets_dst, "default")
        os.makedirs(default_dst, exist_ok=True)
        for fname in sorted(os.listdir(default_src)):
            src_f = os.path.join(default_src, fname)
            if os.path.isfile(src_f) and fname.lower().endswith((".gif", ".ico")):
                shutil.copy2(src_f, os.path.join(default_dst, fname))

    presets_src = os.path.join(root, "assets", "presets")
    if os.path.isdir(presets_src):
        presets_dst = os.path.join(assets_dst, "presets")
        os.makedirs(presets_dst, exist_ok=True)
        for pid in sorted(os.listdir(presets_src)):
            pdir = os.path.join(presets_src, pid)
            if not os.path.isdir(pdir):
                continue
            pdst = os.path.join(presets_dst, pid)
            os.makedirs(pdst, exist_ok=True)
            for fname in sorted(os.listdir(pdir)):
                src_f = os.path.join(pdir, fname)
                if os.path.isfile(src_f) and fname.lower().endswith(".gif"):
                    shutil.copy2(src_f, os.path.join(pdst, fname))

    brands_src = os.path.join(root, "assets", "brands")
    if os.path.isdir(brands_src):
        brands_dst = os.path.join(assets_dst, "brands")
        os.makedirs(brands_dst, exist_ok=True)
        for fname in sorted(os.listdir(brands_src)):
            src_f = os.path.join(brands_src, fname)
            if os.path.isfile(src_f) and fname.lower().endswith(".png"):
                shutil.copy2(src_f, os.path.join(brands_dst, fname))

    guide_path = os.path.join(bundle_dir, "使用说明-便携版.txt")
    with open(guide_path, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write(QUICKSTART_TEXT)


def build_zip(bundle_dir, zip_path):
    """将 bundle_dir 打包为单顶层目录 claude-pet/ 的 ZIP，并生成同目录 .sha256。"""
    os.makedirs(os.path.dirname(zip_path), exist_ok=True)
    parent = os.path.dirname(bundle_dir)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for dirpath, dirnames, filenames in os.walk(bundle_dir):
            dirnames.sort()
            filenames.sort()
            for fname in filenames:
                full = os.path.join(dirpath, fname)
                arcname = os.path.relpath(full, parent)
                zf.write(full, arcname)

    h = hashlib.sha256()
    with open(zip_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    digest = h.hexdigest()
    sha_path = zip_path + ".sha256"
    with open(sha_path, "w", encoding="utf-8") as fh:
        fh.write(f"{digest}  {os.path.basename(zip_path)}\n")
    return zip_path, sha_path, digest


def main():
    parser = argparse.ArgumentParser(description="构建 Claude Pet Windows 便携版 ZIP")
    parser.add_argument("--version", default="", help="可选版本号（如 v4.2.0），用于 ZIP 文件名")
    parser.add_argument("--skip-pyinstaller", action="store_true", help="跳过 PyInstaller，仅组装并压缩")
    parser.add_argument("--no-zip", action="store_true", help="仅生成目录，不打包 ZIP")
    args = parser.parse_args()

    if not args.skip_pyinstaller:
        spec = os.path.join(ROOT, "packaging", "claude-pet.spec")
        cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", spec]
        print("Running:", " ".join(cmd))
        subprocess.run(cmd, cwd=ROOT, check=True)

    stage_extras(BUNDLE_DIR, ROOT)
    print(f"Staged portable directory: {BUNDLE_DIR}")

    if args.no_zip:
        return 0

    ver = args.version.strip().lstrip("v")
    name = f"claude-pet-v{ver}-win-x64.zip" if ver else "claude-pet-win-x64.zip"
    zip_path, sha_path, digest = build_zip(BUNDLE_DIR, os.path.join(DIST_DIR, name))
    size_mb = os.path.getsize(zip_path) / (1024 * 1024)
    print(f"Created {zip_path} ({size_mb:.1f} MB)")
    print(f"SHA256 ({sha_path}): {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
