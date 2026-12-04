# -*- coding: utf-8 -*-
"""首次启动 3 步引导向导（主题外观 / 本机 AI 工具自动检测接入 / 桌面形态）。"""

import os
import shutil
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import agent_stats, install_hooks
from .common import DEFAULT_ASSET_DIR, get_theme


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

    gem_st = agent_stats.gemini_hooks_status(home_dir=base_home)
    gemini_cli_installed = bool(gem_st.get("cli_found")) or os.path.isdir(os.path.join(base_home, ".gemini"))
    gemini_hooks_installed = bool(gem_st.get("installed"))

    cur_st = agent_stats.cursor_hooks_status(home_dir=base_home)
    cursor_installed = os.path.isdir(os.path.join(base_home, ".cursor"))
    cursor_hooks_installed = bool(cur_st.get("installed"))

    copilot_detected = False
    try:
        from .providers import copilot as cp_mod
        tok, _ = cp_mod.discover_copilot_token(
            secrets=None,
            home_dir=base_home,
            local_appdata="" if home_dir is not None else None,
            allow_gh=(home_dir is None),
        )
        copilot_detected = bool(tok)
    except Exception:
        copilot_detected = False

    opencode_detected = (
        os.path.isfile(os.path.join(base_home, ".local", "share", "opencode", "opencode.db"))
        or os.path.isdir(os.path.join(base_home, ".local", "share", "opencode", "storage"))
    )

    return {
        "claude_installed": bool(claude_installed),
        "claude_connected": bool(claude_connected),
        "codex_installed": bool(codex_installed),
        "antigravity_detected": bool(antigravity_detected),
        "gemini_cli_installed": bool(gemini_cli_installed),
        "gemini_hooks_installed": bool(gemini_hooks_installed),
        "cursor_installed": bool(cursor_installed),
        "cursor_hooks_installed": bool(cursor_hooks_installed),
        "copilot_detected": bool(copilot_detected),
        "opencode_detected": bool(opencode_detected),
        "is_windows": sys.platform == "win32",
    }


class WelcomeDialog(QDialog):
    """首次启动 3 步引导向导：外观主题 → 本机 AI 工具一键接入 → 桌面形态。"""

    def __init__(self, pet, detected=None, parent=None):
        super().__init__(parent)
        self.pet = pet
        self.detected = detected if detected is not None else detect_local_ai()
        self._selected_theme = get_theme()
        self._selected_skin = getattr(pet, "skin", "default") or "default"
        self._desktop_mode = "both"  # "both" | "pet_only" | "strip_only"
        self.setWindowTitle("欢迎使用 Claude Pet")
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        self.setFixedWidth(440)

        from .panel import make_box, make_label
        self._make_box = make_box
        self._make_label = make_label

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(10)

        # ---- 顶部：角色头像 + 欢迎标题 ----
        head = QHBoxLayout()
        head.setSpacing(12)
        self.avatar = QLabel()
        self.avatar.setFixedSize(56, 56)
        self.avatar.setAlignment(Qt.AlignCenter)
        self._refresh_avatar(self._selected_skin)
        head.addWidget(self.avatar)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        title_col.addWidget(make_label("👋 欢迎来到 Claude Pet", "title"))
        title_col.addWidget(make_label("3 步完成个性化配置，随时可在 ⚙ 设置里调整", "sub", wrap=True))
        head.addLayout(title_col, 1)
        root.addLayout(head)

        # ---- 步骤指示条（可直接点击跳转） ----
        step_row = QHBoxLayout()
        step_row.setSpacing(6)
        self.step_group = QButtonGroup(self)
        self.step_btns = []
        for idx, title in enumerate(("1. 外观风格", "2. 接入 AI", "3. 桌面形态")):
            b = QPushButton(title)
            b.setObjectName("navPill")
            b.setCheckable(True)
            b.setChecked(idx == 0)
            b.setCursor(Qt.PointingHandCursor)
            self.step_group.addButton(b, idx)
            self.step_btns.append(b)
            step_row.addWidget(b, 1)
        self.step_group.idClicked.connect(self.set_step)
        root.addLayout(step_row)

        # ---- 3 页向导堆叠 ----
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_step_look())
        self.stack.addWidget(self._build_step_ai())
        self.stack.addWidget(self._build_step_layout())
        root.addWidget(self.stack, 1)

        # ---- 底部操作栏 ----
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.skip_btn = QPushButton("稍后再说")
        self.skip_btn.setObjectName("smallBtn")
        self.skip_btn.setCursor(Qt.PointingHandCursor)
        self.skip_btn.clicked.connect(self._on_skip)
        foot.addWidget(self.skip_btn)
        foot.addStretch(1)

        self.prev_btn = QPushButton("上一步")
        self.prev_btn.setObjectName("smallBtn")
        self.prev_btn.setCursor(Qt.PointingHandCursor)
        self.prev_btn.clicked.connect(lambda: self.set_step(self.stack.currentIndex() - 1))
        foot.addWidget(self.prev_btn)

        self.next_btn = QPushButton("下一步 →")
        self.next_btn.setObjectName("primary")
        self.next_btn.setCursor(Qt.PointingHandCursor)
        self.next_btn.clicked.connect(lambda: self.set_step(self.stack.currentIndex() + 1))
        foot.addWidget(self.next_btn)

        self.start_btn = QPushButton("✨ 开始使用")
        self.start_btn.setObjectName("primary")
        self.start_btn.setCursor(Qt.PointingHandCursor)
        self.start_btn.setDefault(True)
        self.start_btn.clicked.connect(self._on_start)
        foot.addWidget(self.start_btn)
        root.addLayout(foot)

        self._apply_dialog_style()
        self.set_step(0)

    def _apply_dialog_style(self):
        from .common import palette
        from .panel import panel_qss
        t = self._selected_theme or get_theme()
        c = palette(t)["card"]
        bg = f"rgb({c[0]}, {c[1]}, {c[2]})"
        self.setStyleSheet(panel_qss(t) + f"\nQDialog {{ background: {bg}; }}\n")

    def _refresh_avatar(self, skin_id):
        from .animator import skin_dir_for
        from .common import ASSET_DIR
        sdir = skin_dir_for(skin_id, ASSET_DIR, DEFAULT_ASSET_DIR)
        idle_gif = os.path.join(sdir, "06_idle.gif")
        if not os.path.isfile(idle_gif):
            idle_gif = os.path.join(DEFAULT_ASSET_DIR, "06_idle.gif")
        if os.path.isfile(idle_gif):
            pix = QPixmap(idle_gif)
            if not pix.isNull():
                self.avatar.setPixmap(pix.scaled(52, 52, Qt.KeepAspectRatio, Qt.FastTransformation))

    def _build_step_look(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        tbox, tl = self._make_box()
        tl.addWidget(self._make_label("🎨 选择主题风格（可实时预览）", "h"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        self.theme_btns = {}
        self.theme_group = QButtonGroup(self)
        themes = (
            ("light", "☀ 浅粉（默认）"),
            ("dark", "☾ 暗夜粉"),
            ("glass_dark", "◈ 玻璃深"),
            ("glass_light", "◇ 玻璃浅"),
        )
        for idx, (tk, label) in enumerate(themes):
            b = QPushButton(label)
            b.setObjectName("navPill")
            b.setCheckable(True)
            b.setChecked(tk == self._selected_theme)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, m=tk: self._pick_theme(m))
            self.theme_group.addButton(b)
            self.theme_btns[tk] = b
            grid.addWidget(b, idx // 2, idx % 2)
        tl.addLayout(grid)
        lay.addWidget(tbox)

        sbox, sl = self._make_box()
        sl.addWidget(self._make_label("🐾 选择内置像素角色", "h"))
        srow = QHBoxLayout()
        srow.setSpacing(6)
        self.skin_group = QButtonGroup(self)
        self.skin_btns = {}
        for sid, label in (("default", "Hanaki"), ("preset/cat", "像素橘猫"), ("preset/bot", "赛博小机")):
            b = QPushButton(label)
            b.setObjectName("navPill")
            b.setCheckable(True)
            b.setChecked(sid == self._selected_skin)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, s=sid: self._pick_skin(s))
            self.skin_group.addButton(b)
            self.skin_btns[sid] = b
            srow.addWidget(b, 1)
        sl.addLayout(srow)
        sl.addWidget(self._make_label("后续支持拖入 .petpkg / .zip 皮肤包、精灵表或直接点击 3×3 动作图换皮", "tiny", wrap=True))
        lay.addWidget(sbox)
        lay.addStretch(1)
        return page

    def _build_step_ai(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        box, bl = self._make_box()
        bl.setSpacing(7)
        bl.addWidget(self._make_label("⚡ 自动检测本机 AI 工具（勾选即一键接入）", "h"))

        self.chk_claude = QCheckBox()
        if self.detected.get("claude_connected"):
            self.chk_claude.setText("✳ Claude Code（已连接 ✓）")
            self.chk_claude.setChecked(True)
            self.chk_claude.setEnabled(False)
        elif self.detected.get("claude_installed"):
            self.chk_claude.setText("✳ 一键连接 Claude Code（自动写入通知与状态栏）")
            self.chk_claude.setChecked(True)
        else:
            self.chk_claude.setText("✳ 连接 Claude Code（未检测到本机目录）")
            self.chk_claude.setChecked(False)
        bl.addWidget(self.chk_claude)

        codex_found = bool(self.detected.get("codex_installed"))
        self.chk_codex = QCheckBox(
            "◎ 开启 Codex 看板与状态联动" + ("（已检测到）" if codex_found else "（未检测到）")
        )
        self.chk_codex.setChecked(codex_found)
        bl.addWidget(self.chk_codex)

        ag_found = bool(self.detected.get("antigravity_detected"))
        self.chk_ag = QCheckBox(
            "✦ 开启 Gemini (Antigravity) 额度监控" + ("（已检测到）" if ag_found else "（未检测到）")
        )
        self.chk_ag.setChecked(ag_found)
        bl.addWidget(self.chk_ag)

        cp_found = bool(self.detected.get("copilot_detected"))
        self.chk_copilot = QCheckBox(
            "⌘ 开启 GitHub Copilot 实时额度" + ("（已检测到登录）" if cp_found else "（未检测到）")
        )
        self.chk_copilot.setChecked(cp_found)
        bl.addWidget(self.chk_copilot)

        gem_found = bool(self.detected.get("gemini_cli_installed"))
        gem_conn = bool(self.detected.get("gemini_hooks_installed"))
        self.chk_gemini_cli = QCheckBox(
            "✦ Gemini CLI Hook（已接入 ✓）" if gem_conn
            else ("✦ 一键接入 Gemini CLI Hook" + ("（已检测到）" if gem_found else "（未检测到）"))
        )
        self.chk_gemini_cli.setChecked(gem_conn or gem_found)
        if gem_conn:
            self.chk_gemini_cli.setEnabled(False)
        bl.addWidget(self.chk_gemini_cli)

        cur_found = bool(self.detected.get("cursor_installed"))
        cur_conn = bool(self.detected.get("cursor_hooks_installed"))
        self.chk_cursor = QCheckBox(
            "▸ Cursor Hook（已接入 ✓）" if cur_conn
            else ("▸ 一键接入 Cursor Hook" + ("（已检测到）" if cur_found else "（未检测到）"))
        )
        self.chk_cursor.setChecked(cur_conn or cur_found)
        if cur_conn:
            self.chk_cursor.setEnabled(False)
        bl.addWidget(self.chk_cursor)

        if self.detected.get("opencode_detected"):
            bl.addWidget(self._make_label("✓ 已检测到 OpenCode 本地数据库，将自动零配置汇总到统一统计", "good", wrap=True))
        else:
            bl.addWidget(self._make_label("OpenCode / Cline / Roo Code 本地日志会自动后台汇总，无需配置", "tiny", wrap=True))
        lay.addWidget(box)
        lay.addStretch(1)
        return page

    def _build_step_layout(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        mbox, ml = self._make_box()
        ml.addWidget(self._make_label("🖥 选择桌面展示形态", "h"))
        self.mode_group = QButtonGroup(self)
        self.mode_btns = {}
        modes = (
            ("both", "✨ 桌宠 + 顶部灵动岛（推荐）", "同时显示 Hanaki 桌宠与顶部悬浮额度条"),
            ("pet_only", "🐾 仅显示桌宠", "干净桌面，点击桌宠查看看板"),
            ("strip_only", "📊 精简仅灵动岛", "仅保留顶部迷你额度条，随时可从托盘呼出桌宠"),
        )
        for mk, title, desc in modes:
            b = QPushButton(f"{title}\n{desc}")
            b.setObjectName("navPill")
            b.setCheckable(True)
            b.setChecked(mk == self._desktop_mode)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, m=mk: self._pick_desktop_mode(m))
            self.mode_group.addButton(b)
            self.mode_btns[mk] = b
            ml.addWidget(b)

        self.chk_autostart = QCheckBox("🚀 开机自动启动桌宠")
        self.chk_autostart.setChecked(False)
        if not self.detected.get("is_windows"):
            self.chk_autostart.hide()
        ml.addWidget(self.chk_autostart)
        lay.addWidget(mbox)

        tips_box, tl = self._make_box()
        tl.setSpacing(4)
        tl.addWidget(self._make_label("💡 快捷小贴士", "h"))
        for line in (
            "• 单击桌宠打开看板，拖动可挪位置，右键托盘可一键切主题或仅藏桌宠",
            "• 老板键 Alt+Shift+P 一键隐藏全部窗口，Alt+Shift+D 快捷勿扰",
            "• 统计页支持一键导出 CSV / JSON 与精美分享卡片 PNG",
        ):
            tl.addWidget(self._make_label(line, "tiny", wrap=True))
        lay.addWidget(tips_box)
        lay.addStretch(1)
        return page

    def _pick_theme(self, mode):
        self._selected_theme = mode
        fn = getattr(self.pet, "set_theme_mode", None)
        if callable(fn):
            fn(mode)
        self._apply_dialog_style()

    def _pick_skin(self, skin_id):
        self._selected_skin = skin_id
        self._refresh_avatar(skin_id)
        fn = getattr(self.pet, "set_skin", None)
        if callable(fn):
            fn(skin_id)

    def _pick_desktop_mode(self, mode):
        self._desktop_mode = mode

    def set_step(self, idx):
        idx = max(0, min(self.stack.count() - 1, int(idx)))
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.step_btns):
            b.setChecked(i == idx)
        self.prev_btn.setVisible(idx > 0)
        is_last = (idx == self.stack.count() - 1)
        self.next_btn.setVisible(not is_last)
        self.start_btn.setVisible(is_last)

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

        # 3. Antigravity & GitHub Copilot 额度来源
        if hasattr(pet, "provider_configs") and hasattr(pet, "save_provider_configs"):
            confs = list(pet.provider_configs())
            changed = False
            if self.chk_ag.isChecked() and not any(c.get("kind") == "antigravity" for c in confs):
                confs.append({"id": "antigravity", "kind": "antigravity", "name": "Gemini (AG)"})
                notes.append("已开启 Gemini")
                changed = True
            if self.chk_copilot.isChecked() and not any(c.get("kind") == "copilot" for c in confs):
                confs.append({"id": "copilot", "kind": "copilot", "name": "Copilot"})
                notes.append("已开启 Copilot")
                changed = True
            if changed:
                pet.save_provider_configs(confs)

        # 4. Gemini CLI / Cursor 一键 Hook
        if self.chk_gemini_cli.isEnabled() and self.chk_gemini_cli.isChecked():
            fn = getattr(pet, "install_gemini_cli_hooks", None)
            if callable(fn):
                ok, _ = fn()
                if ok:
                    notes.append("Gemini CLI 已接入")
        if self.chk_cursor.isEnabled() and self.chk_cursor.isChecked():
            fn = getattr(pet, "install_cursor_hooks", None)
            if callable(fn):
                ok, _ = fn()
                if ok:
                    notes.append("Cursor 已接入")

        # 5. 桌面展示形态
        strip = getattr(pet, "strip", None)
        if self._desktop_mode == "pet_only" and strip is not None:
            if hasattr(strip, "set_enabled"):
                strip.set_enabled(False)
        elif self._desktop_mode == "strip_only":
            if strip is not None and hasattr(strip, "set_enabled"):
                strip.set_enabled(True)
            fn = getattr(pet, "set_pet_only_hidden", None)
            if callable(fn):
                fn(True)
        elif self._desktop_mode == "both" and strip is not None:
            if hasattr(strip, "set_enabled"):
                strip.set_enabled(True)

        # 6. 开机自启（仅 Windows 且用户显式勾选）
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
            self.pet.say("准备就绪：" + " · ".join(notes[:3]), 5500)
        elif hasattr(self.pet, "say"):
            self.pet.say("我来啦！点我就能看额度与设置哦～", 5000)
