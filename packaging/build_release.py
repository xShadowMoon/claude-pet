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

# Launcher and hook scripts staged from scripts/ into the portable root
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

本便携版已内置 Python、PySide6、psutil、tzdata 以及一套原创 16-bit 像素风默认角色，
无需安装 Python，无需另外找素材，解压即可直接运行！

快速上手（2 步）：
1. 启动桌宠：直接双击 claude-pet.exe（或双击 run.bat），即可看到桌宠。
2. 联动 Claude Code（可选）：双击 install-hooks.bat，自动写入 hooks 与状态栏。

自定义你的专属像素风角色（可选）：
- 打开 ⚙ 设置 → 🎨 外观与皮肤，在 3x3 动作图里点任意图片即可直接替换！
- 查看 docs\\ASSET-PROMPTS.md，复制通用像素风 AI 提示词生成 3x3 精灵表，在设置页一键导入换皮。
- 右键桌宠 → 检查更新，可一键自动更新并保留 data\\ 与自定义皮肤。

常用工具：
- run-debug.bat     带控制台窗口启动，方便查看日志报错
- check.bat         一键自检运行环境、素材、hooks 与端口连通性
- remove-hooks.bat  仅卸载本桌宠写入的 Claude Code hooks
- pet.bat           命令行遥控桌宠（如：pet.bat focus / pet.bat slice 精灵表.png）
- agent.bat         在另一台电脑上运行，向主电脑同步用量数据

提示：
- 解压后的整个文件夹可以随意移动；移动路径后请重新双击一次 install-hooks.bat。
- 所有本地缓存与日志保存在本目录的 data\\ 文件夹内。
"""


def stage_extras(bundle_dir, root=ROOT):
    """把启动脚本、文档、内置原创像素默认角色（assets/default/）与便携版使用说明复制到打包目录。"""
    os.makedirs(bundle_dir, exist_ok=True)
    for rel in SCRIPT_FILES:
        src = os.path.join(root, "scripts", rel)
        if not os.path.isfile(src):
            src = os.path.join(root, rel)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(bundle_dir, rel))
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
    # 仅打包内置原创默认角色 assets/default/*.gif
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
            if os.path.isfile(src_f) and fname.lower().endswith(".gif"):
                shutil.copy2(src_f, os.path.join(default_dst, fname))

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
