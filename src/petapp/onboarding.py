# -*- coding: utf-8 -*-
"""首次启动自动检测与一屏引导卡片（小白开箱即用）。"""

import os
import shutil
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from . import install_hooks
from .common import DEFAULT_ASSET_DIR


def detect_local_ai(home_dir=None, claude_settings_path=None):
    """零配置扫描本机已安装的 AI 编程工具，供首次引导和默认开关参考。"""
    base_home = os.path.expanduser("~") if home_dir is None else str(home_dir)
    if home_dir is None:
        claude_dir = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(base_home, ".claude")
    else:
        claude_dir = os.path.join(base_home, ".claude")
    settings_file = claude_settings_path or os.path.join(claude_dir, "settings.json")

    claude_installed = os.path.isdir(claude_dir) or (home_dir is None and bool(shutil.which("claude")))
    claude_connected = install_hooks.is_hooks_installed(path=settings_file)

    codex_dir = os.path.join(base_home, ".codex")
    codex_installed = os.path.isdir(codex_dir) or (home_dir is None and bool(shutil.which("codex")))

    ag_dir = os.path.join(base_home, ".gemini", "antigravity")
    antigravity_detected = os.path.isdir(ag_dir)
    if not antigravity_detected and home_dir is None:
        try:
            from .providers import antigravity as ag_mod
            antigravity_detected = bool(ag_mod.detect_processes())
        except Exception:
            antigravity_detected = False

    return {
        "claude_installed": bool(claude_installed),
        "claude_connected": bool(claude_connected),
        "codex_installed": bool(codex_installed),
        "antigravity_detected": bool(antigravity_detected),
        "is_windows": sys.platform == "win32",
    }


class WelcomeDialog(QDialog):
    """首次启动一屏引导卡片：自动勾选检测到的 AI 工具，点一下即完成接入。"""

    def __init__(self, pet, detected=None, parent=None):
        super().__init__(parent)
        self.pet = pet
        self.detected = detected if detected is not None else detect_local_ai()
        self.setWindowTitle("欢迎使用 Claude Pet")
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        self.setFixedWidth(410)

        from .common import get_theme
        from .panel import make_box, make_label, panel_qss
        bg = "rgb(24, 26, 33)" if get_theme() == "dark" else "rgb(255, 253, 254)"
        self.setStyleSheet(panel_qss() + f"\nQDialog {{ background: {bg}; }}\n")

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(12)

        # ---- 顶部：像素角色头像 + 欢迎标题 ----
        head = QHBoxLayout()
        head.setSpacing(12)
        avatar = QLabel()
        avatar.setFixedSize(56, 56)
        avatar.setAlignment(Qt.AlignCenter)
        idle_gif = os.path.join(DEFAULT_ASSET_DIR, "06_idle.gif")
        if os.path.isfile(idle_gif):
            pix = QPixmap(idle_gif)
            if not pix.isNull():
                avatar.setPixmap(pix.scaled(52, 52, Qt.KeepAspectRatio, Qt.FastTransformation))
        head.addWidget(avatar)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        title_col.addWidget(make_label("👋 欢迎来到 Claude Pet", "title"))
        title_col.addWidget(make_label("桌宠已就位，勾选你要联动的 AI 工具即可开箱使用", "sub", wrap=True))
        head.addLayout(title_col, 1)
        root.addLayout(head)

        # ---- 自动检测与一键接入 ----
        box, bl = make_box()
        bl.setSpacing(8)
        bl.addWidget(make_label("⚡ 一键接入本机 AI 工具", "h"))

        self.chk_claude = QCheckBox()
        if self.detected.get("claude_connected"):
            self.chk_claude.setText("✳ Claude Code（已连接 ✓）")
            self.chk_claude.setChecked(True)
            self.chk_claude.setEnabled(False)
        elif self.detected.get("claude_installed"):
            self.chk_claude.setText("✳ 一键连接 Claude Code（自动写入通知与状态栏）")
            self.chk_claude.setChecked(True)
        else:
            self.chk_claude.setText("✳ 连接 Claude Code（未检测到本机目录，可稍后开启）")
            self.chk_claude.setChecked(False)
        bl.addWidget(self.chk_claude)

        codex_found = bool(self.detected.get("codex_installed"))
        self.chk_codex = QCheckBox(
            "◎ 开启 Codex 看板与状态联动" + ("（已检测到本机目录）" if codex_found else "（未检测到）")
        )
        self.chk_codex.setChecked(codex_found)
        bl.addWidget(self.chk_codex)

        ag_found = bool(self.detected.get("antigravity_detected"))
        self.chk_ag = QCheckBox(
            "✦ 开启 Antigravity 额度监控" + ("（已检测到本机环境）" if ag_found else "（未检测到）")
        )
        self.chk_ag.setChecked(ag_found)
        bl.addWidget(self.chk_ag)

        self.chk_autostart = QCheckBox("🚀 开机自动启动桌宠")
        self.chk_autostart.setChecked(False)
        if not self.detected.get("is_windows"):
            self.chk_autostart.hide()
        bl.addWidget(self.chk_autostart)
        root.addWidget(box)

        # ---- 3 条上手小提示 ----
        tips_box, tl = make_box()
        tl.setSpacing(4)
        tl.addWidget(make_label("💡 3 步快速上手", "h"))
        for line in (
            "• 单击桌宠打开用量看板，拖动可挪位置，悬停看剩余额度",
            "• 点右上角 ⚙ 设置可点击图片换皮、切暗夜主题、调大小",
            "• 每天自动静默检查更新，有新版时 ⚙ 会亮点提醒",
        ):
            tl.addWidget(make_label(line, "tiny", wrap=True))
        root.addWidget(tips_box)

        # ---- 底部操作栏 ----
        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.addStretch(1)
        self.skip_btn = QPushButton("稍后再说")
        self.skip_btn.setObjectName("smallBtn")
        self.skip_btn.setCursor(Qt.PointingHandCursor)
        self.skip_btn.clicked.connect(self._on_skip)
        foot.addWidget(self.skip_btn)

        self.start_btn = QPushButton("✨ 开始使用")
        self.start_btn.setObjectName("primary")
        self.start_btn.setCursor(Qt.PointingHandCursor)
        self.start_btn.setDefault(True)
        self.start_btn.clicked.connect(self._on_start)
        foot.addWidget(self.start_btn)
        root.addLayout(foot)

    def apply_selections(self):
        """应用引导页勾选项并返回简要状态汇总列表。"""
        pet = self.pet
        notes = []

        # 1. Claude Code 一键连接（仅在勾选且尚未连接时写入）
        if self.chk_claude.isEnabled() and self.chk_claude.isChecked():
            fn = getattr(pet, "connect_claude_hooks", None)
            if callable(fn):
                ok, msg = fn(quiet=True)
                notes.append("Claude Code 已连接" if ok else msg)

        # 2. Codex 开关
        codex_on = bool(self.chk_codex.isChecked())
        if hasattr(pet, "_toggle") and getattr(pet, "codex_on", None) != codex_on:
            pet._toggle("codex_on", "codex", codex_on)
        elif hasattr(pet, "settings"):
            pet.settings.setValue("codex", codex_on)

        # 3. Antigravity 额度来源（勾选且尚未开启时自动加入配置）
        if self.chk_ag.isChecked() and hasattr(pet, "provider_configs") and hasattr(pet, "save_provider_configs"):
            confs = list(pet.provider_configs())
            if not any(c.get("kind") == "antigravity" for c in confs):
                confs.append({"id": "antigravity", "kind": "antigravity", "name": "Antigravity"})
                pet.save_provider_configs(confs)
                notes.append("已开启 Antigravity")

        # 4. 开机自启（仅 Windows 且用户显式勾选）
        if self.chk_autostart.isVisible() and self.chk_autostart.isChecked():
            fn = getattr(pet, "set_autostart", None)
            if callable(fn):
                fn(True)

        if hasattr(pet, "settings"):
            pet.settings.setValue("onboarded_v1", True)
        return notes

    def _on_skip(self):
        if hasattr(self.pet, "settings"):
            self.pet.settings.setValue("onboarded_v1", True)
        self.reject()

    def _on_start(self):
        notes = self.apply_selections()
        self.accept()
        if notes and hasattr(self.pet, "say"):
            self.pet.say("准备就绪：" + " · ".join(notes[:2]), 5500)
        elif hasattr(self.pet, "say"):
            self.pet.say("我来啦！点我就能看额度与设置哦～", 5000)
