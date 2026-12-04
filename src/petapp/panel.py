# -*- coding: utf-8 -*-
"""按助手分组展示额度、会话与历史统计。

两个助手大标签下的页面组成：
- 额度：5 小时和本周还剩多少、几点重置、照现在的速度多久用完、附加额度、额外用量、本周用在哪。
- 用量统计：今天 / 近 7 天 / 近 30 天 / 本月 / 全部用了多少 token、按 API 价相当于多少钱、
  柱状图、缓存命中率、一年活跃热力图、按模型 / 项目分、最费的会话（点开看明细）、价格表、订阅回本。
- 会话：每个 Claude Code 会话现在在干什么，点一下把它的窗口叫出来；下面是自定义小组件。
- 电脑：CPU、内存、显卡、系统盘、电池、网速。
"""

import sys
import threading
import time

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractSpinBox, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFrame,
                               QGraphicsDropShadowEffect, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizeGrip,
                               QSizePolicy, QSlider, QStackedWidget, QToolButton, QToolTip, QVBoxLayout, QWidget)

from . import winutil
from .common import (APP_VERSION, BAD, GLASS_OPACITY_MAX, GLASS_OPACITY_MIN, GOOD, MUTED, ROSE,
                     THEME_LABELS, WARN, WEEK, fmt_ago, fmt_clock, fmt_hm, fmt_money, fmt_span, fmt_tokens,
                     get_glass_opacity, get_theme, glass_card_alpha, is_dark_theme, is_glass_theme,
                     next_theme, palette, provider_rgb, remain_rgb, set_glass_opacity)
from .dashboard import UnifiedStatsPage
from .sessions import STATE_RGB, clip
from .sysinfo import SysInfo, fmt_bytes

FONT_FAMILIES = ["Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI"]
MODEL_RGB = [ROSE, WEEK, GOOD, WARN, (160, 120, 230), (90, 180, 210)]
MIX_RGB = {"Claude Code": ROSE, "聊天": WEEK, "Cowork": GOOD, "其它": (200, 180, 190)}
TABS = ("额度", "会话", "统计")

QSS = """
QWidget { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"; font-size: 13px; color: rgb(72, 56, 66); }
#card { background: rgb(255, 253, 254); border: 1px solid rgb(236, 170, 196); border-radius: 16px; }
QLabel { background: transparent; }
QLabel[role="title"] { font-size: 14px; font-weight: 700; }
QLabel[role="chip"] { color: rgb(214, 92, 140); background: rgb(252, 228, 238); border-radius: 8px; padding: 1px 7px; font-size: 11px; font-weight: 700; }
QLabel[role="h"] { font-size: 13px; font-weight: 700; }
QLabel[role="big"] { font-size: 28px; font-weight: 800; }
QLabel[role="mid"] { font-size: 20px; font-weight: 700; }
QLabel[role="sub"] { color: rgb(150, 128, 140); font-size: 12px; }
QLabel[role="tiny"] { color: rgb(170, 150, 160); font-size: 11px; }
QLabel[role="warn"] { color: rgb(214, 84, 70); font-size: 12px; }
QLabel[role="good"] { color: rgb(52, 150, 98); font-size: 12px; }
QFrame#box { background: rgb(255, 247, 250); border: 1px solid rgb(246, 216, 229); border-radius: 12px; }
QFrame#row { background: rgb(255, 247, 250); border: 1px solid rgb(246, 216, 229); border-radius: 12px; }
QFrame#row:hover { border: 1px solid rgb(236, 170, 196); background: rgb(255, 242, 247); }
QPushButton#tab { border: none; padding: 5px 12px; border-radius: 10px; color: rgb(150, 128, 140); background: transparent; font-size: 13px; }
QPushButton#tab:checked { background: rgb(252, 228, 238); color: rgb(214, 92, 140); font-weight: 700; }
QPushButton#tab:hover:!checked { background: rgb(253, 240, 245); }
QPushButton#iconTab { border: none; padding: 4px 5px; border-radius: 9px; color: rgb(150, 128, 140); background: transparent; font-size: 14px; min-width: 20px; }
QPushButton#iconTab:checked { background: rgb(252, 228, 238); color: rgb(214, 92, 140); }
QPushButton#iconTab:hover:!checked { background: rgb(253, 240, 245); color: rgb(214, 92, 140); }
QPushButton#iconTab[hasUpdate="true"] { color: rgb(214, 72, 124); font-weight: 700; }
QPushButton#navChip { border: 1px solid rgb(244, 218, 230); border-radius: 9px; padding: 3px 6px; color: rgb(124, 102, 114); background: rgb(255, 249, 252); font-size: 12px; font-weight: 600; }
QPushButton#navChip:hover:!checked { background: rgb(253, 238, 245); color: rgb(72, 56, 66); }
QPushButton#navChip:checked { background: rgb(252, 224, 236); border-color: rgb(232, 152, 186); color: rgb(214, 82, 134); font-weight: 700; }
QPushButton#miniPill { border: 1px solid rgb(242, 213, 227); border-radius: 8px; padding: 2px 7px; background: rgb(255, 250, 253); color: rgb(120, 96, 110); font-size: 11px; }
QPushButton#miniPill:hover { background: rgb(252, 228, 238); border-color: rgb(236, 170, 196); color: rgb(214, 92, 140); }
QPushButton#providerTab { border: 1px solid rgb(242, 213, 227); border-radius: 10px; padding: 5px 5px; font-size: 12px; font-weight: 700; background: rgb(255, 249, 252); color: rgb(140, 120, 132); }
QPushButton#providerTab:hover:!checked { background: rgb(253, 240, 245); color: rgb(110, 86, 98); }
QPushButton#providerTab:checked { background: rgb(252, 228, 238); border-color: rgb(236, 170, 196); color: rgb(214, 92, 140); }
QPushButton#providerTab[kind="codex"]:checked { background: rgb(239, 235, 255); border-color: rgb(189, 180, 234); color: rgb(126, 108, 192); }
QPushButton#providerTab[kind="antigravity"]:checked { background: rgb(232, 244, 255); border-color: rgb(148, 198, 242); color: rgb(42, 120, 198); }
QPushButton#providerTab[kind="deepseek"]:checked { background: rgb(236, 240, 255); border-color: rgb(164, 180, 240); color: rgb(72, 102, 210); }
QPushButton#providerTab[kind="custom"]:checked { background: rgb(232, 248, 240); border-color: rgb(144, 214, 178); color: rgb(42, 146, 94); }
QPushButton#providerTab[kind="manage"] { padding: 5px 6px; min-width: 26px; }
QToolButton#slotBtn { border: 1px solid rgb(244, 216, 229); border-radius: 10px; padding: 4px 2px; background: rgb(255, 252, 254); color: rgb(104, 84, 96); font-size: 11px; }
QToolButton#slotBtn:hover { border-color: rgb(228, 138, 174); background: rgb(253, 238, 245); color: rgb(214, 92, 140); }
QPushButton#icon { border: none; border-radius: 9px; padding: 3px 5px; color: rgb(150, 128, 140); background: transparent; font-size: 13px; min-width: 20px; }
QPushButton#icon:hover { background: rgb(252, 228, 238); color: rgb(214, 92, 140); }
QPushButton#collapseBtn { border: none; background: transparent; text-align: left; font-size: 13px; font-weight: 700; color: rgb(72, 56, 66); padding: 2px 0; }
QPushButton#collapseBtn:hover { color: rgb(214, 92, 140); }
QPushButton#smallBtn { border: 1px solid rgb(242, 213, 227); border-radius: 8px; padding: 3px 8px; background: rgb(255, 249, 252); color: rgb(72, 56, 66); font-size: 12px; }
QPushButton#smallBtn:hover { background: rgb(252, 228, 238); border-color: rgb(236, 170, 196); color: rgb(214, 92, 140); }
QPushButton#smallBtn:disabled { color: rgb(190, 175, 184); border-color: rgb(245, 228, 235); }
QPushButton#primary { border: 1px solid rgb(224, 106, 152); border-radius: 9px; padding: 4px 10px; background-color: rgb(232, 118, 162); color: white; font-size: 12px; font-weight: 700; }
QPushButton#primary:hover { background-color: rgb(218, 96, 144); border-color: rgb(206, 84, 132); }
QPushButton#primary:disabled { background-color: rgb(238, 190, 208); border-color: rgb(238, 190, 208); color: white; }
QLineEdit, QPlainTextEdit, QComboBox, QDoubleSpinBox { background: white; border: 1px solid rgb(242, 213, 227); border-radius: 8px; padding: 3px 6px; }
QLineEdit:focus, QPlainTextEdit:focus, QDoubleSpinBox:focus { border-color: rgb(232, 118, 162); }
QPushButton#soft { border: 1px solid rgb(242, 213, 227); border-radius: 10px; padding: 4px 12px; background: rgb(255, 249, 252); color: rgb(214, 92, 140); }
QPushButton#soft:hover { background: rgb(252, 228, 238); }
QFrame#navSide { background: rgb(255, 247, 250); border: 1px solid rgb(246, 216, 229); border-radius: 12px; }
QPushButton#navBtn { border: none; border-radius: 9px; padding: 8px 11px; text-align: left; background: transparent; color: rgb(118, 96, 108); font-size: 13px; font-weight: 600; }
QPushButton#navBtn:hover:!checked { background: rgb(253, 238, 245); color: rgb(72, 56, 66); }
QPushButton#navBtn:checked { background: rgb(252, 224, 236); color: rgb(214, 82, 134); font-weight: 700; }
QPushButton#navPill { border: 1px solid rgb(244, 216, 229); border-radius: 9px; padding: 4px 4px; background: rgb(255, 249, 252); color: rgb(124, 104, 116); font-size: 12px; font-weight: 600; }
QPushButton#navPill:hover:!checked { background: rgb(253, 238, 245); color: rgb(72, 56, 66); }
QPushButton#navPill:checked { background: rgb(252, 224, 236); border-color: rgb(232, 152, 186); color: rgb(214, 82, 134); font-weight: 700; }
QScrollArea { background: transparent; border: none; }
#holder { background: transparent; }
QStackedWidget { background: transparent; }
QScrollBar:vertical { width: 6px; background: transparent; margin: 4px 0; }
QScrollBar::handle:vertical { background: rgb(240, 200, 216); border-radius: 3px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QToolTip { color: rgb(72, 56, 66); background: rgb(255, 253, 254); border: 1px solid rgb(236, 170, 196); padding: 4px; }
"""

QSS_DARK = """
QWidget { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"; font-size: 13px; color: rgb(245, 236, 242); }
#card { background: rgb(25, 21, 30); border: 1.5px solid rgb(186, 108, 146); border-radius: 16px; }
QLabel { background: transparent; }
QLabel[role="title"] { font-size: 14px; font-weight: 700; color: rgb(250, 240, 246); }
QLabel[role="chip"] { color: rgb(248, 146, 190); background: rgb(66, 38, 56); border: 1px solid rgb(146, 82, 114); border-radius: 8px; padding: 1px 7px; font-size: 11px; font-weight: 700; }
QLabel[role="h"] { font-size: 13px; font-weight: 700; }
QLabel[role="big"] { font-size: 28px; font-weight: 800; }
QLabel[role="mid"] { font-size: 20px; font-weight: 700; }
QLabel[role="sub"] { color: rgb(180, 154, 172); font-size: 12px; }
QLabel[role="tiny"] { color: rgb(150, 128, 144); font-size: 11px; }
QLabel[role="warn"] { color: rgb(248, 122, 134); font-size: 12px; }
QLabel[role="good"] { color: rgb(94, 210, 150); font-size: 12px; }
QFrame#box { background: rgb(36, 29, 42); border: 1px solid rgb(104, 68, 90); border-radius: 12px; }
QFrame#row { background: rgb(36, 29, 42); border: 1px solid rgb(104, 68, 90); border-radius: 12px; }
QFrame#row:hover { border: 1px solid rgb(216, 124, 168); background: rgb(48, 36, 54); }
QPushButton#tab { border: none; padding: 5px 12px; border-radius: 10px; color: rgb(178, 152, 170); background: transparent; font-size: 13px; }
QPushButton#tab:checked { background: rgb(72, 40, 60); color: rgb(248, 146, 190); font-weight: 700; }
QPushButton#tab:hover:!checked { background: rgb(48, 36, 54); }
QPushButton#iconTab { border: none; padding: 4px 5px; border-radius: 9px; color: rgb(178, 152, 170); background: transparent; font-size: 14px; min-width: 20px; }
QPushButton#iconTab:checked { background: rgb(72, 40, 60); color: rgb(248, 146, 190); }
QPushButton#iconTab:hover:!checked { background: rgb(48, 36, 54); color: rgb(248, 146, 190); }
QPushButton#iconTab[hasUpdate="true"] { color: rgb(252, 144, 190); font-weight: 700; }
QPushButton#navChip { border: 1px solid rgb(96, 64, 84); border-radius: 9px; padding: 3px 6px; color: rgb(186, 162, 178); background: rgb(36, 29, 42); font-size: 12px; font-weight: 600; }
QPushButton#navChip:hover:!checked { background: rgb(50, 38, 56); border-color: rgb(164, 96, 132); color: rgb(248, 238, 244); }
QPushButton#navChip:checked { background: rgb(74, 42, 62); border-color: rgb(224, 126, 172); color: rgb(252, 156, 198); font-weight: 700; }
QPushButton#miniPill { border: 1px solid rgb(108, 72, 94); border-radius: 8px; padding: 2px 7px; background: rgb(40, 32, 46); color: rgb(210, 184, 200); font-size: 11px; }
QPushButton#miniPill:hover { background: rgb(72, 40, 60); border-color: rgb(216, 120, 166); color: rgb(252, 156, 198); }
QPushButton#providerTab { border: 1px solid rgb(98, 66, 86); border-radius: 10px; padding: 5px 5px; font-size: 12px; font-weight: 700; background: rgb(36, 29, 42); color: rgb(186, 162, 178); }
QPushButton#providerTab:hover:!checked { background: rgb(50, 38, 56); border-color: rgb(164, 96, 132); color: rgb(248, 238, 244); }
QPushButton#providerTab:checked { background: rgb(74, 42, 62); border-color: rgb(224, 122, 168); color: rgb(252, 154, 196); }
QPushButton#providerTab[kind="codex"]:checked { background: rgb(50, 40, 72); border-color: rgb(150, 126, 212); color: rgb(192, 178, 248); }
QPushButton#providerTab[kind="antigravity"]:checked { background: rgb(36, 44, 68); border-color: rgb(104, 152, 218); color: rgb(140, 202, 255); }
QPushButton#providerTab[kind="deepseek"]:checked { background: rgb(44, 38, 70); border-color: rgb(134, 132, 224); color: rgb(172, 180, 255); }
QPushButton#providerTab[kind="custom"]:checked { background: rgb(32, 50, 46); border-color: rgb(88, 174, 134); color: rgb(118, 224, 168); }
QPushButton#providerTab[kind="manage"] { padding: 5px 6px; min-width: 26px; }
QToolButton#slotBtn { border: 1px solid rgb(104, 68, 90); border-radius: 10px; padding: 4px 2px; background: rgb(30, 24, 36); color: rgb(222, 200, 214); font-size: 11px; }
QToolButton#slotBtn:hover { border-color: rgb(228, 124, 172); background: rgb(62, 38, 54); color: rgb(252, 156, 198); }
QPushButton#icon { border: none; border-radius: 9px; padding: 3px 5px; color: rgb(184, 156, 174); background: transparent; font-size: 13px; min-width: 20px; }
QPushButton#icon:hover { background: rgb(64, 38, 56); color: rgb(252, 154, 196); }
QPushButton#collapseBtn { border: none; background: transparent; text-align: left; font-size: 13px; font-weight: 700; color: rgb(245, 236, 242); padding: 2px 0; }
QPushButton#collapseBtn:hover { color: rgb(248, 146, 190); }
QPushButton#smallBtn { border: 1px solid rgb(112, 74, 98); border-radius: 8px; padding: 3px 8px; background: rgb(44, 34, 52); color: rgb(240, 228, 236); font-size: 12px; }
QPushButton#smallBtn:hover { background: rgb(72, 40, 60); border-color: rgb(220, 122, 168); color: rgb(252, 156, 198); }
QPushButton#smallBtn:disabled { color: rgb(118, 98, 112); border-color: rgb(66, 48, 60); background: rgb(32, 26, 38); }
QPushButton#primary { border: 1px solid rgb(232, 114, 164); border-radius: 9px; padding: 4px 10px; background-color: rgb(224, 102, 154); color: white; font-size: 12px; font-weight: 700; }
QPushButton#primary:hover { background-color: rgb(238, 120, 170); border-color: rgb(246, 142, 186); }
QPushButton#primary:disabled { background-color: rgb(78, 52, 66); border-color: rgb(78, 52, 66); color: rgb(150, 128, 140); }
QLineEdit, QPlainTextEdit, QComboBox, QDoubleSpinBox { background: rgb(24, 19, 29); color: rgb(245, 236, 242); border: 1px solid rgb(112, 74, 98); border-radius: 8px; padding: 3px 6px; }
QLineEdit:focus, QPlainTextEdit:focus, QDoubleSpinBox:focus { border-color: rgb(246, 138, 184); }
QComboBox QAbstractItemView { background: rgb(34, 27, 40); color: rgb(245, 236, 242); selection-background-color: rgb(74, 42, 62); }
QCheckBox { color: rgb(236, 224, 232); }
QPushButton#soft { border: 1px solid rgb(124, 80, 108); border-radius: 10px; padding: 4px 12px; background: rgb(50, 36, 56); color: rgb(248, 146, 190); }
QPushButton#soft:hover { background: rgb(74, 42, 62); border-color: rgb(220, 122, 168); }
QFrame#navSide { background: rgb(33, 27, 39); border: 1px solid rgb(104, 68, 90); border-radius: 12px; }
QPushButton#navBtn { border: none; border-radius: 9px; padding: 8px 11px; text-align: left; background: transparent; color: rgb(188, 164, 180); font-size: 13px; font-weight: 600; }
QPushButton#navBtn:hover:!checked { background: rgb(50, 38, 56); color: rgb(248, 238, 244); }
QPushButton#navBtn:checked { background: rgb(74, 42, 62); color: rgb(252, 154, 196); font-weight: 700; }
QPushButton#navPill { border: 1px solid rgb(98, 66, 86); border-radius: 9px; padding: 4px 4px; background: rgb(36, 29, 42); color: rgb(186, 162, 178); font-size: 12px; font-weight: 600; }
QPushButton#navPill:hover:!checked { background: rgb(50, 38, 56); color: rgb(248, 238, 244); }
QPushButton#navPill:checked { background: rgb(74, 42, 62); border-color: rgb(220, 122, 168); color: rgb(252, 154, 196); font-weight: 700; }
QScrollArea { background: transparent; border: none; }
#holder { background: transparent; }
QStackedWidget { background: transparent; }
QScrollBar:vertical { width: 6px; background: transparent; margin: 4px 0; }
QScrollBar::handle:vertical { background: rgb(146, 92, 122); border-radius: 3px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QToolTip { color: rgb(245, 236, 242); background: rgb(34, 27, 40); border: 1px solid rgb(186, 108, 146); padding: 4px; }
"""


QSS_GLASS_DARK = """
QWidget { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI"; font-size: 13px; color: rgb(246, 249, 255); }
#card { background: rgba(16, 22, 36, 132); border: 1.2px solid rgba(255, 255, 255, 74); border-radius: 18px; }
QLabel { background: transparent; }
QLabel[role="title"] { font-size: 14px; font-weight: 700; color: rgb(252, 254, 255); }
QLabel[role="chip"] { color: rgb(138, 212, 255); background: rgba(108, 190, 255, 42); border: 1px solid rgba(132, 206, 255, 86); border-radius: 8px; padding: 1px 7px; font-size: 11px; font-weight: 700; }
QLabel[role="h"] { font-size: 13px; font-weight: 700; color: rgb(246, 249, 255); }
QLabel[role="big"] { font-size: 28px; font-weight: 800; color: rgb(255, 255, 255); }
QLabel[role="mid"] { font-size: 19px; font-weight: 700; color: rgb(250, 252, 255); }
QLabel[role="sub"] { color: rgb(186, 198, 218); font-size: 12px; }
QLabel[role="tiny"] { color: rgb(156, 170, 194); font-size: 11px; }
QLabel[role="warn"] { color: rgb(255, 136, 130); font-size: 12px; }
QLabel[role="good"] { color: rgb(98, 226, 162); font-size: 12px; }
QFrame#box { background: rgba(255, 255, 255, 18); border: 1px solid rgba(255, 255, 255, 38); border-radius: 14px; }
QFrame#row { background: rgba(255, 255, 255, 16); border: 1px solid rgba(255, 255, 255, 34); border-radius: 12px; }
QFrame#row:hover { border: 1px solid rgba(255, 255, 255, 76); background: rgba(255, 255, 255, 28); }
QPushButton#tab { border: 1px solid transparent; padding: 5px 12px; border-radius: 11px; color: rgb(184, 198, 218); background: transparent; font-size: 13px; }
QPushButton#tab:checked { background: rgba(255, 255, 255, 34); border: 1px solid rgba(255, 255, 255, 68); color: rgb(255, 255, 255); font-weight: 700; }
QPushButton#tab:hover:!checked { background: rgba(255, 255, 255, 20); color: rgb(246, 250, 255); }
QPushButton#iconTab { border: 1px solid transparent; padding: 4px 5px; border-radius: 10px; color: rgb(186, 200, 222); background: transparent; font-size: 14px; min-width: 20px; }
QPushButton#iconTab:checked { background: rgba(255, 255, 255, 34); border: 1px solid rgba(255, 255, 255, 68); color: rgb(146, 218, 255); }
QPushButton#iconTab:hover:!checked { background: rgba(255, 255, 255, 22); color: rgb(252, 254, 255); }
QPushButton#iconTab[hasUpdate="true"] { color: rgb(134, 212, 255); font-weight: 700; }
QPushButton#navChip { border: 1px solid rgba(255, 255, 255, 34); border-radius: 10px; padding: 3px 6px; color: rgb(192, 204, 224); background: rgba(255, 255, 255, 16); font-size: 12px; font-weight: 600; }
QPushButton#navChip:hover:!checked { background: rgba(255, 255, 255, 28); color: rgb(252, 254, 255); }
QPushButton#navChip:checked { background: rgba(108, 190, 255, 48); border-color: rgba(146, 214, 255, 130); color: rgb(255, 255, 255); font-weight: 700; }
QPushButton#miniPill { border: 1px solid rgba(255, 255, 255, 34); border-radius: 8px; padding: 2px 7px; background: rgba(255, 255, 255, 16); color: rgb(222, 232, 248); font-size: 11px; }
QPushButton#miniPill:hover { background: rgba(108, 190, 255, 38); border-color: rgba(136, 212, 255, 135); color: white; }
QPushButton#providerTab { border: 1px solid rgba(255, 255, 255, 32); border-radius: 11px; padding: 5px 5px; font-size: 12px; font-weight: 700; background: rgba(255, 255, 255, 16); color: rgb(194, 206, 226); }
QPushButton#providerTab:hover:!checked { background: rgba(255, 255, 255, 28); color: rgb(252, 254, 255); }
QPushButton#providerTab:checked { background: rgba(224, 126, 92, 58); border-color: rgba(244, 164, 132, 155); color: rgb(255, 232, 220); }
QPushButton#providerTab[kind="codex"]:checked { background: rgba(76, 184, 176, 56); border-color: rgba(116, 220, 212, 155); color: rgb(216, 254, 250); }
QPushButton#providerTab[kind="antigravity"]:checked { background: rgba(94, 154, 248, 58); border-color: rgba(142, 194, 255, 160); color: rgb(228, 242, 255); }
QPushButton#providerTab[kind="deepseek"]:checked { background: rgba(112, 132, 244, 58); border-color: rgba(154, 174, 255, 160); color: rgb(232, 238, 255); }
QPushButton#providerTab[kind="custom"]:checked { background: rgba(84, 196, 136, 56); border-color: rgba(124, 230, 174, 155); color: rgb(220, 254, 236); }
QPushButton#providerTab[kind="manage"] { padding: 5px 6px; min-width: 26px; }
QToolButton#slotBtn { border: 1px solid rgba(255, 255, 255, 32); border-radius: 11px; padding: 4px 2px; background: rgba(255, 255, 255, 16); color: rgb(226, 234, 248); font-size: 11px; }
QToolButton#slotBtn:hover { border-color: rgba(124, 202, 255, 145); background: rgba(108, 190, 255, 34); color: rgb(255, 255, 255); }
QPushButton#icon { border: none; border-radius: 10px; padding: 3px 5px; color: rgb(186, 200, 222); background: transparent; font-size: 13px; min-width: 20px; }
QPushButton#icon:hover { background: rgba(255, 255, 255, 28); color: rgb(255, 255, 255); }
QPushButton#collapseBtn { border: none; background: transparent; text-align: left; font-size: 13px; font-weight: 700; color: rgb(246, 249, 255); padding: 2px 0; }
QPushButton#collapseBtn:hover { color: rgb(134, 212, 255); }
QPushButton#smallBtn { border: 1px solid rgba(255, 255, 255, 38); border-radius: 9px; padding: 3px 8px; background: rgba(255, 255, 255, 20); color: rgb(244, 248, 255); font-size: 12px; }
QPushButton#smallBtn:hover { background: rgba(255, 255, 255, 36); border-color: rgba(134, 212, 255, 135); color: rgb(255, 255, 255); }
QPushButton#smallBtn:disabled { color: rgb(126, 140, 162); border-color: rgba(255, 255, 255, 16); background: rgba(255, 255, 255, 10); }
QPushButton#primary { border: 1px solid rgba(146, 214, 255, 175); border-radius: 10px; padding: 4px 10px; background-color: rgba(46, 142, 245, 200); color: white; font-size: 12px; font-weight: 700; }
QPushButton#primary:hover { background-color: rgba(68, 158, 255, 228); border-color: rgba(176, 226, 255, 210); }
QPushButton#primary:disabled { background-color: rgba(255, 255, 255, 20); border-color: rgba(255, 255, 255, 24); color: rgb(146, 158, 178); }
QLineEdit, QPlainTextEdit, QComboBox, QDoubleSpinBox { background: rgba(10, 14, 24, 108); color: rgb(246, 250, 255); border: 1px solid rgba(255, 255, 255, 42); border-radius: 9px; padding: 3px 6px; }
QLineEdit:focus, QPlainTextEdit:focus, QDoubleSpinBox:focus { border-color: rgba(124, 202, 255, 200); }
QComboBox QAbstractItemView { background: rgba(18, 24, 38, 220); color: rgb(246, 250, 255); selection-background-color: rgba(108, 190, 255, 72); border: 1px solid rgba(255, 255, 255, 56); }
QCheckBox { color: rgb(236, 242, 252); }
QPushButton#soft { border: 1px solid rgba(255, 255, 255, 40); border-radius: 10px; padding: 4px 12px; background: rgba(255, 255, 255, 22); color: rgb(144, 216, 255); }
QPushButton#soft:hover { background: rgba(108, 190, 255, 42); }
QFrame#navSide { background: rgba(255, 255, 255, 16); border: 1px solid rgba(255, 255, 255, 34); border-radius: 14px; }
QPushButton#navBtn { border: none; border-radius: 10px; padding: 8px 11px; text-align: left; background: transparent; color: rgb(190, 202, 222); font-size: 13px; font-weight: 600; }
QPushButton#navBtn:hover:!checked { background: rgba(255, 255, 255, 22); color: rgb(252, 254, 255); }
QPushButton#navBtn:checked { background: rgba(108, 190, 255, 46); color: rgb(255, 255, 255); font-weight: 700; }
QPushButton#navPill { border: 1px solid rgba(255, 255, 255, 34); border-radius: 10px; padding: 4px 8px; background: rgba(255, 255, 255, 16); color: rgb(192, 204, 224); font-size: 12px; font-weight: 600; }
QPushButton#navPill:hover:!checked { background: rgba(255, 255, 255, 28); color: rgb(252, 254, 255); }
QPushButton#navPill:checked { background: rgba(108, 190, 255, 52); border-color: rgba(146, 216, 255, 145); color: rgb(255, 255, 255); font-weight: 700; }
QScrollArea { background: transparent; border: none; }
#holder { background: transparent; }
QStackedWidget { background: transparent; }
QScrollBar:vertical { width: 6px; background: transparent; margin: 4px 0; }
QScrollBar::handle:vertical { background: rgba(255, 255, 255, 68); border-radius: 3px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QToolTip { color: rgb(246, 250, 255); background: rgba(16, 22, 36, 192); border: 1px solid rgba(255, 255, 255, 62); border-radius: 8px; padding: 5px 7px; }
QMenu { background: rgba(16, 22, 36, 196); color: rgb(246, 250, 255); border: 1px solid rgba(255, 255, 255, 62); border-radius: 12px; padding: 4px; }
QMenu::item { padding: 5px 14px; border-radius: 7px; }
QMenu::item:selected { background: rgba(108, 190, 255, 62); }
"""

QSS_GLASS_LIGHT = """
QWidget { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI"; font-size: 13px; color: rgb(20, 28, 42); }
#card { background: rgba(244, 248, 255, 144); border: 1.2px solid rgba(255, 255, 255, 215); border-radius: 18px; }
QLabel { background: transparent; }
QLabel[role="title"] { font-size: 14px; font-weight: 700; color: rgb(16, 24, 38); }
QLabel[role="chip"] { color: rgb(10, 114, 242); background: rgba(10, 122, 255, 28); border: 1px solid rgba(10, 122, 255, 58); border-radius: 8px; padding: 1px 7px; font-size: 11px; font-weight: 700; }
QLabel[role="h"] { font-size: 13px; font-weight: 700; color: rgb(20, 28, 42); }
QLabel[role="big"] { font-size: 28px; font-weight: 800; color: rgb(14, 22, 36); }
QLabel[role="mid"] { font-size: 19px; font-weight: 700; color: rgb(18, 26, 40); }
QLabel[role="sub"] { color: rgb(66, 82, 106); font-size: 12px; }
QLabel[role="tiny"] { color: rgb(88, 104, 128); font-size: 11px; }
QLabel[role="warn"] { color: rgb(206, 56, 52); font-size: 12px; }
QLabel[role="good"] { color: rgb(24, 146, 88); font-size: 12px; }
QFrame#box { background: rgba(255, 255, 255, 106); border: 1px solid rgba(255, 255, 255, 185); border-radius: 14px; }
QFrame#row { background: rgba(255, 255, 255, 96); border: 1px solid rgba(255, 255, 255, 170); border-radius: 12px; }
QFrame#row:hover { border: 1px solid rgba(10, 122, 255, 130); background: rgba(255, 255, 255, 152); }
QPushButton#tab { border: 1px solid transparent; padding: 5px 12px; border-radius: 11px; color: rgb(68, 84, 108); background: transparent; font-size: 13px; }
QPushButton#tab:checked { background: rgba(255, 255, 255, 178); border: 1px solid rgba(255, 255, 255, 230); color: rgb(10, 114, 242); font-weight: 700; }
QPushButton#tab:hover:!checked { background: rgba(255, 255, 255, 110); color: rgb(20, 28, 42); }
QPushButton#iconTab { border: 1px solid transparent; padding: 4px 5px; border-radius: 10px; color: rgb(68, 84, 108); background: transparent; font-size: 14px; min-width: 20px; }
QPushButton#iconTab:checked { background: rgba(255, 255, 255, 178); border: 1px solid rgba(255, 255, 255, 228); color: rgb(10, 114, 242); }
QPushButton#iconTab:hover:!checked { background: rgba(255, 255, 255, 122); color: rgb(10, 114, 242); }
QPushButton#iconTab[hasUpdate="true"] { color: rgb(10, 114, 242); font-weight: 700; }
QPushButton#navChip { border: 1px solid rgba(255, 255, 255, 165); border-radius: 10px; padding: 3px 6px; color: rgb(62, 78, 102); background: rgba(255, 255, 255, 106); font-size: 12px; font-weight: 600; }
QPushButton#navChip:hover:!checked { background: rgba(255, 255, 255, 166); color: rgb(20, 28, 42); }
QPushButton#navChip:checked { background: rgba(255, 255, 255, 200); border-color: rgba(10, 122, 255, 145); color: rgb(10, 114, 242); font-weight: 700; }
QPushButton#miniPill { border: 1px solid rgba(255, 255, 255, 165); border-radius: 8px; padding: 2px 7px; background: rgba(255, 255, 255, 116); color: rgb(52, 68, 92); font-size: 11px; }
QPushButton#miniPill:hover { background: rgba(10, 122, 255, 28); border-color: rgba(10, 122, 255, 140); color: rgb(10, 114, 242); }
QPushButton#providerTab { border: 1px solid rgba(255, 255, 255, 165); border-radius: 11px; padding: 5px 5px; font-size: 12px; font-weight: 700; background: rgba(255, 255, 255, 108); color: rgb(62, 78, 102); }
QPushButton#providerTab:hover:!checked { background: rgba(255, 255, 255, 172); color: rgb(20, 28, 42); }
QPushButton#providerTab:checked { background: rgba(224, 126, 92, 42); border-color: rgba(212, 108, 74, 145); color: rgb(166, 62, 32); }
QPushButton#providerTab[kind="codex"]:checked { background: rgba(76, 184, 176, 42); border-color: rgba(56, 164, 156, 145); color: rgb(20, 116, 108); }
QPushButton#providerTab[kind="antigravity"]:checked { background: rgba(10, 122, 255, 34); border-color: rgba(10, 122, 255, 135); color: rgb(10, 96, 214); }
QPushButton#providerTab[kind="deepseek"]:checked { background: rgba(94, 118, 236, 36); border-color: rgba(94, 118, 236, 138); color: rgb(48, 74, 196); }
QPushButton#providerTab[kind="custom"]:checked { background: rgba(52, 178, 118, 36); border-color: rgba(52, 178, 118, 138); color: rgb(20, 124, 72); }
QPushButton#providerTab[kind="manage"] { padding: 5px 6px; min-width: 26px; }
QToolButton#slotBtn { border: 1px solid rgba(255, 255, 255, 165); border-radius: 11px; padding: 4px 2px; background: rgba(255, 255, 255, 116); color: rgb(46, 60, 82); font-size: 11px; }
QToolButton#slotBtn:hover { border-color: rgba(10, 122, 255, 140); background: rgba(10, 122, 255, 26); color: rgb(10, 114, 242); }
QPushButton#icon { border: none; border-radius: 10px; padding: 3px 5px; color: rgb(68, 84, 108); background: transparent; font-size: 13px; min-width: 20px; }
QPushButton#icon:hover { background: rgba(255, 255, 255, 146); color: rgb(10, 114, 242); }
QPushButton#collapseBtn { border: none; background: transparent; text-align: left; font-size: 13px; font-weight: 700; color: rgb(20, 28, 42); padding: 2px 0; }
QPushButton#collapseBtn:hover { color: rgb(10, 114, 242); }
QPushButton#smallBtn { border: 1px solid rgba(255, 255, 255, 175); border-radius: 9px; padding: 3px 8px; background: rgba(255, 255, 255, 126); color: rgb(20, 28, 42); font-size: 12px; }
QPushButton#smallBtn:hover { background: rgba(255, 255, 255, 196); border-color: rgba(10, 122, 255, 140); color: rgb(10, 114, 242); }
QPushButton#smallBtn:disabled { color: rgb(138, 150, 168); border-color: rgba(255, 255, 255, 96); background: rgba(255, 255, 255, 68); }
QPushButton#primary { border: 1px solid rgba(10, 122, 255, 210); border-radius: 10px; padding: 4px 10px; background-color: rgba(10, 122, 255, 212); color: white; font-size: 12px; font-weight: 700; }
QPushButton#primary:hover { background-color: rgba(0, 108, 236, 232); border-color: rgba(0, 108, 236, 232); }
QPushButton#primary:disabled { background-color: rgba(10, 122, 255, 90); border-color: transparent; color: white; }
QLineEdit, QPlainTextEdit, QComboBox, QDoubleSpinBox { background: rgba(255, 255, 255, 134); color: rgb(20, 28, 42); border: 1px solid rgba(130, 152, 188, 92); border-radius: 9px; padding: 3px 6px; }
QLineEdit:focus, QPlainTextEdit:focus, QDoubleSpinBox:focus { border-color: rgb(10, 122, 255); }
QComboBox QAbstractItemView { background: rgba(246, 249, 255, 224); color: rgb(20, 28, 42); selection-background-color: rgba(10, 122, 255, 42); }
QCheckBox { color: rgb(24, 34, 50); }
QPushButton#soft { border: 1px solid rgba(255, 255, 255, 175); border-radius: 10px; padding: 4px 12px; background: rgba(255, 255, 255, 126); color: rgb(10, 114, 242); }
QPushButton#soft:hover { background: rgba(10, 122, 255, 26); }
QFrame#navSide { background: rgba(255, 255, 255, 104); border: 1px solid rgba(255, 255, 255, 180); border-radius: 14px; }
QPushButton#navBtn { border: none; border-radius: 10px; padding: 8px 11px; text-align: left; background: transparent; color: rgb(62, 78, 102); font-size: 13px; font-weight: 600; }
QPushButton#navBtn:hover:!checked { background: rgba(255, 255, 255, 132); color: rgb(20, 28, 42); }
QPushButton#navBtn:checked { background: rgba(10, 122, 255, 32); color: rgb(10, 114, 242); font-weight: 700; }
QPushButton#navPill { border: 1px solid rgba(255, 255, 255, 165); border-radius: 10px; padding: 4px 8px; background: rgba(255, 255, 255, 106); color: rgb(62, 78, 102); font-size: 12px; font-weight: 600; }
QPushButton#navPill:hover:!checked { background: rgba(255, 255, 255, 166); color: rgb(20, 28, 42); }
QPushButton#navPill:checked { background: rgba(255, 255, 255, 200); border-color: rgba(10, 122, 255, 145); color: rgb(10, 114, 242); font-weight: 700; }
QScrollArea { background: transparent; border: none; }
#holder { background: transparent; }
QStackedWidget { background: transparent; }
QScrollBar:vertical { width: 6px; background: transparent; margin: 4px 0; }
QScrollBar::handle:vertical { background: rgba(92, 114, 152, 98); border-radius: 3px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QToolTip { color: rgb(20, 28, 42); background: rgba(248, 251, 255, 198); border: 1px solid rgba(255, 255, 255, 210); border-radius: 8px; padding: 5px 7px; }
QMenu { background: rgba(246, 249, 255, 204); color: rgb(20, 28, 42); border: 1px solid rgba(255, 255, 255, 215); border-radius: 12px; padding: 4px; }
QMenu::item { padding: 5px 14px; border-radius: 7px; }
QMenu::item:selected { background: rgba(10, 122, 255, 34); color: rgb(10, 114, 242); }
"""


def panel_qss(theme=None):
    t = theme or get_theme()
    if t == "glass_dark":
        ca = glass_card_alpha("glass_dark")
        box_a = max(6, min(46, int(round(ca * 0.16))))
        row_a = max(5, min(38, int(round(ca * 0.13))))
        qss = (
            QSS_GLASS_DARK
            .replace("rgba(16, 22, 36, 132)", f"rgba(16, 22, 36, {ca})")
            .replace("QFrame#box { background: rgba(255, 255, 255, 18);", f"QFrame#box {{ background: rgba(255, 255, 255, {box_a});")
            .replace("QFrame#row { background: rgba(255, 255, 255, 16);", f"QFrame#row {{ background: rgba(255, 255, 255, {row_a});")
        )
        if sys.platform.startswith("win"):
            qss = qss.replace("border-radius: 18px;", "border-radius: 8px;", 1)
        return qss + (
            '\nQPushButton#providerTab[kind="copilot"]:checked { background: rgba(146, 126, 250, 58); border-color: rgba(176, 160, 255, 165); color: rgb(236, 232, 255); }\n'
            'QSlider::groove:horizontal { height: 5px; border-radius: 2px; background: rgba(255, 255, 255, 42); }\n'
            'QSlider::sub-page:horizontal { height: 5px; border-radius: 2px; background: rgba(112, 194, 255, 210); }\n'
            'QSlider::handle:horizontal { width: 13px; height: 13px; margin: -4px 0; border-radius: 6px; background: rgb(246, 250, 255); border: 1px solid rgba(112, 194, 255, 200); }\n'
        )
    if t == "glass_light":
        ca = glass_card_alpha("glass_light")
        box_a = max(16, min(195, int(round(ca * 0.62))))
        row_a = max(14, min(180, int(round(ca * 0.56))))
        qss = (
            QSS_GLASS_LIGHT
            .replace("rgba(244, 248, 255, 144)", f"rgba(244, 248, 255, {ca})")
            .replace("QFrame#box { background: rgba(255, 255, 255, 106);", f"QFrame#box {{ background: rgba(255, 255, 255, {box_a});")
            .replace("QFrame#row { background: rgba(255, 255, 255, 96);", f"QFrame#row {{ background: rgba(255, 255, 255, {row_a});")
        )
        if sys.platform.startswith("win"):
            qss = qss.replace("border-radius: 18px;", "border-radius: 8px;", 1)
        return qss + (
            '\nQPushButton#providerTab[kind="copilot"]:checked { background: rgba(146, 126, 250, 36); border-color: rgba(132, 112, 240, 145); color: rgb(88, 66, 206); }\n'
            'QSlider::groove:horizontal { height: 5px; border-radius: 2px; background: rgba(120, 142, 178, 72); }\n'
            'QSlider::sub-page:horizontal { height: 5px; border-radius: 2px; background: rgba(10, 122, 255, 210); }\n'
            'QSlider::handle:horizontal { width: 13px; height: 13px; margin: -4px 0; border-radius: 6px; background: white; border: 1px solid rgba(10, 122, 255, 180); }\n'
        )
    extra = (
        '\nQPushButton#providerTab[kind="copilot"]:checked { background: rgb(58, 42, 82); border-color: rgb(166, 144, 252); color: rgb(228, 220, 255); }\n'
        if t == "dark" else
        '\nQPushButton#providerTab[kind="copilot"]:checked { background: rgb(242, 238, 255); border-color: rgb(156, 138, 244); color: rgb(92, 70, 202); }\n'
    )
    return (QSS_DARK if t == "dark" else QSS) + extra


# ---------------------------------------------------------------------------
# 小部件
# ---------------------------------------------------------------------------

def make_label(text="", role=None, wrap=False):
    lab = QLabel(text)
    if role:
        lab.setProperty("role", role)
    lab.setWordWrap(wrap)
    return lab


def set_role(widget, role):
    if widget.property("role") == role:
        return
    widget.setProperty("role", role)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def make_box(name="box"):
    frame = QFrame()
    frame.setObjectName(name)
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(12, 10, 12, 10)
    lay.setSpacing(5)
    return frame, lay


def _sync_parent_scroll(widget):
    """动态增删卡片或折叠展开后，同步外层 _FitScrollArea 的高度与宽度，防止内容被压扁或裁切。"""
    p = widget
    while p is not None:
        if hasattr(p, "sync_width"):
            p.sync_width()
            QTimer.singleShot(0, p.sync_width)
            return
        p = p.parentWidget()


class CollapsibleBox(QFrame):
    """可折叠分组卡片：标题行点一下展开/收起，右侧可放快捷控件（如预设选择框）。"""

    def __init__(self, title, expanded=False, right_widget=None, icon=None):
        super().__init__()
        self.setObjectName("box")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._title = title
        self._expanded = bool(expanded)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.toggle_btn = QPushButton()
        self.toggle_btn.setObjectName("collapseBtn")
        self.toggle_btn.setCursor(Qt.PointingHandCursor)
        if icon is not None:
            self.toggle_btn.setIcon(icon)
            self.toggle_btn.setIconSize(QSize(14, 14))
        self.toggle_btn.clicked.connect(lambda: self.set_expanded(not self._expanded))
        head.addWidget(self.toggle_btn, 1)
        if right_widget is not None:
            head.addWidget(right_widget)
        lay.addLayout(head)
        self.body = QWidget()
        self.body.setAutoFillBackground(False)
        self.body.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 2, 0, 2)
        self.body_lay.setSpacing(6)
        lay.addWidget(self.body)
        self._sync(resync_scroll=False)

    def set_title(self, title):
        self._title = title
        self._sync(resync_scroll=False)

    def set_expanded(self, on):
        self._expanded = bool(on)
        self._sync(resync_scroll=True)

    def _sync(self, resync_scroll=True):
        arrow = "▾" if self._expanded else "▸"
        self.toggle_btn.setText(f"{arrow} {self._title}")
        self.body.setVisible(self._expanded)
        self.updateGeometry()
        if resync_scroll:
            _sync_parent_scroll(self)


def clear_layout(lay):
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def load_rgb(pct):
    """占用越高越红。"""
    if pct is None:
        return (190, 180, 186)
    if pct < 60:
        return GOOD
    if pct < 85:
        return WARN
    return BAD


class Bar(QWidget):
    def __init__(self, height=8):
        super().__init__()
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.frac = 0.0
        self.color = QColor(*GOOD)
        self.segments = None

    def set(self, frac, rgb):
        frac = max(0.0, min(1.0, float(frac or 0)))
        color = QColor(*rgb)
        if self.segments is None and abs(frac - self.frac) < 1e-4 and color == self.color:
            return
        self.frac, self.color, self.segments = frac, color, None
        self.update()

    def set_segments(self, parts):
        self.segments = [(max(0.0, float(f)), QColor(*c)) for f, c in parts]
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0, 0, self.width(), self.height())
        rad = r.height() / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(*palette()["bar_bg"]))
        p.drawRoundedRect(r, rad, rad)
        if self.segments:
            path = QPainterPath()
            path.addRoundedRect(r, rad, rad)
            p.setClipPath(path)
            x = 0.0
            for frac, color in self.segments:
                w = r.width() * frac
                if w <= 0:
                    continue
                p.setBrush(color)
                p.drawRect(QRectF(x, 0, w, r.height()))
                x += w
            return
        if self.frac > 0:
            p.setBrush(self.color)
            p.drawRoundedRect(QRectF(0, 0, max(r.height(), r.width() * self.frac), r.height()), rad, rad)


class RollLabel(QLabel):
    """数字变的时候滚过去，像余额跳动那样。"""

    def __init__(self, fmt, role="big"):
        super().__init__("—")
        self.setProperty("role", role)
        self._fmt = fmt
        self._val = None
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(700)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(lambda v: self.setText(self._fmt(float(v))))

    def set_value(self, value):
        value = float(value or 0)
        if self._val is None:
            self._val = value
            self.setText(self._fmt(value))
            return
        if abs(value - self._val) < 1e-6:
            return
        start = self._val
        if self._anim.state() == QAbstractAnimation.Running:
            start = float(self._anim.currentValue())
            self._anim.stop()
        self._anim.setStartValue(start)
        self._anim.setEndValue(value)
        self._val = value
        self._anim.start()


class BarChart(QWidget):
    def __init__(self,formatter=fmt_money):
        super().__init__()
        self.formatter=formatter
        self.setMinimumHeight(120)
        self.setMouseTracking(True)
        self.values, self.labels, self.tips, self.ticks, self.hl = [], [], [], set(), -1
        self._sig = None
        self._font = QFont()
        self._font.setFamilies(FONT_FAMILIES)
        self._font.setPixelSize(10)

    def set_data(self, values, labels, tips, ticks, highlight):
        sig = (tuple(round(float(v), 5) for v in values), tuple(labels), highlight)
        if sig == self._sig:
            return
        self._sig = sig
        self.values = [float(v) for v in values]
        self.labels = list(labels)
        self.tips = list(tips)
        self.ticks = set(ticks)
        self.hl = highlight
        self.update()

    def _plot(self):
        return QRectF(4, 16, max(10, self.width() - 8), max(10, self.height() - 34))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setFont(self._font)
        pal = palette()
        n = len(self.values)
        if not n or max(self.values) <= 0:
            p.setPen(QColor(*pal["muted"]))
            p.drawText(self.rect(), Qt.AlignCenter, "暂无记录")
            return
        plot = self._plot()
        vmax = max(self.values)
        slot = plot.width() / n
        bw = max(2.0, slot * 0.64)
        p.setPen(QColor(*pal["muted"]))
        p.drawText(QRectF(plot.x(), 0, plot.width(), 14), Qt.AlignLeft | Qt.AlignVCenter, f"峰值 {self.formatter(vmax)}")
        p.setPen(QColor(*pal["grid_line"]))
        p.drawLine(plot.bottomLeft(), plot.bottomRight())
        p.setPen(Qt.NoPen)
        bar_c = QColor(*pal["chart_bar"])
        hl_c = QColor(*pal["chart_hl"])
        for i, v in enumerate(self.values):
            h = plot.height() * (v / vmax)
            if v > 0:
                h = max(h, 2.0)
            x = plot.x() + i * slot + (slot - bw) / 2
            p.setBrush(hl_c if i == self.hl else bar_c)
            rad = min(3.0, bw / 2, h / 2)
            p.drawRoundedRect(QRectF(x, plot.bottom() - h, bw, h), rad, rad)
        p.setPen(QColor(*pal["muted"]))
        for i in sorted(self.ticks):
            if 0 <= i < n:
                cx = plot.x() + i * slot + slot / 2
                p.drawText(QRectF(cx - 24, plot.bottom() + 3, 48, 14), Qt.AlignCenter, self.labels[i])

    def mouseMoveEvent(self, e):
        n = len(self.values)
        if not n:
            return
        plot = self._plot()
        i = int((e.position().x() - plot.x()) // (plot.width() / n))
        if 0 <= i < min(n, len(self.tips)):
            QToolTip.showText(e.globalPosition().toPoint(), self.tips[i], self)


class Heatmap(QWidget):
    """一年的活跃热力图：一列一周，一格一天，颜色越深用得越多。"""

    def __init__(self):
        super().__init__()
        self.days = []
        self.setFixedHeight(7 * 6 + 4)
        self.setMouseTracking(True)

    def set_days(self, days):
        if days != self.days:
            self.days = list(days)
            _, cell, _ = self._layout()
            if cell:
                self.setFixedHeight(int(7 * cell + 4))
            self.update()

    def _layout(self):
        n = len(self.days)
        if not n:
            return 0, 0.0, 0
        import datetime as _dt
        first = _dt.date.fromisoformat(self.days[0][0])
        offset = first.weekday()                       # 周一在最上面
        cols = (offset + n + 6) // 7
        cell = min(11.0, max(4.0, (self.width() - 4) / max(1, cols)))
        return offset, cell, cols

    def resizeEvent(self, e):
        super().resizeEvent(e)
        _, cell, _ = self._layout()
        if cell:
            self.setFixedHeight(int(7 * cell + 4))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pal = palette()
        offset, cell, _ = self._layout()
        if not self.days:
            return
        top = max([t for _, t in self.days] + [1])
        empty_c = QColor(*pal["heat_empty"])
        lo, hi = pal["heat_low"], pal["heat_high"]
        for i, (_day, tok) in enumerate(self.days):
            pos = i + offset
            x, y = 2 + (pos // 7) * cell, 2 + (pos % 7) * cell
            if tok <= 0:
                c = empty_c
            else:
                k = min(1.0, (tok / top) ** 0.5)
                c = QColor(
                    int(lo[0] + (hi[0] - lo[0]) * k),
                    int(lo[1] + (hi[1] - lo[1]) * k),
                    int(lo[2] + (hi[2] - lo[2]) * k),
                )
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(x, y, cell - 2, cell - 2), 2, 2)

    def mouseMoveEvent(self, e):
        offset, cell, _ = self._layout()
        if not cell:
            return
        col = int((e.position().x() - 2) // cell)
        row = int((e.position().y() - 2) // cell)
        i = col * 7 + row - offset
        if 0 <= row < 7 and 0 <= i < len(self.days):
            day, tok = self.days[i]
            QToolTip.showText(e.globalPosition().toPoint(), f"{day} · {fmt_tokens(tok)} tok", self)


def fmt_cny(usd, rate):
    return f"≈ ¥{usd * rate:,.0f}" if usd * rate >= 100 else f"≈ ¥{usd * rate:.2f}"


def parse_price_text(text):
    """"3 15 0.3" -> [3, 15, 0.3]；空 -> None（恢复默认）；看不懂 -> False。"""
    parts = str(text or "").replace(",", " ").replace("/", " ").split()
    if not parts:
        return None
    try:
        nums = [float(x) for x in parts]
    except ValueError:
        return False
    if len(nums) == 2:
        nums.append(nums[0] * 0.1)
    if len(nums) != 3 or any(x < 0 for x in nums):
        return False
    return nums


# ---------------------------------------------------------------------------
# 额度
# ---------------------------------------------------------------------------

class QuotaPage(QWidget):
    def __init__(self, hub, pet=None):
        super().__init__()
        self.hub = hub
        self.pet = pet
        self._other_keys = None
        self._other_rows = {}
        self._tints = {}
        self._wide = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        self.signin = make_label("", "warn", wrap=True)     # 命令行说登录快到期了
        self.signin.hide()
        lay.addWidget(self.signin)

        self.empty_box, eb = make_box()
        eb.setSpacing(6)
        self.empty_title = make_label("等待 Claude 额度数据", "h")
        eb.addWidget(self.empty_title)
        self.empty = make_label("", "sub", wrap=True)
        eb.addWidget(self.empty)
        empty_acts = QHBoxLayout()
        empty_acts.setSpacing(6)
        self.empty_connect_btn = QPushButton("⚡ 一键连接 Claude Code")
        self.empty_connect_btn.setObjectName("primary")
        self.empty_connect_btn.setCursor(Qt.PointingHandCursor)
        self.empty_connect_btn.clicked.connect(self._on_connect_claude)
        empty_acts.addWidget(self.empty_connect_btn)
        self.empty_refresh_btn = QPushButton("↻ 立即刷新")
        self.empty_refresh_btn.setObjectName("smallBtn")
        self.empty_refresh_btn.setCursor(Qt.PointingHandCursor)
        self.empty_refresh_btn.clicked.connect(lambda: self.hub.refresh_quota(force=True))
        empty_acts.addWidget(self.empty_refresh_btn)
        empty_acts.addStretch(1)
        eb.addLayout(empty_acts)
        lay.addWidget(self.empty_box)

        # 响应式双栏 Bento 网格：宽窗时「5 小时窗口」与「本周 · 全部模型」并排，避免进度条被拉成超长细条
        self.top_grid = QGridLayout()
        self.top_grid.setContentsMargins(0, 0, 0, 0)
        self.top_grid.setHorizontalSpacing(10)
        self.top_grid.setVerticalSpacing(10)

        self.five_box, b = make_box()
        head = QHBoxLayout()
        head.addWidget(make_label("5 小时窗口", "h"))
        head.addStretch(1)
        self.five_used = make_label("", "sub")
        head.addWidget(self.five_used)
        b.addLayout(head)
        row = QHBoxLayout()
        self.five_big = RollLabel(lambda v: f"剩 {v:.0f}%", "big")
        row.addWidget(self.five_big)
        row.addStretch(1)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.five_reset = make_label("", "sub")
        self.five_reset.setAlignment(Qt.AlignRight)
        self.five_left = make_label("", "sub")
        self.five_left.setAlignment(Qt.AlignRight)
        col.addWidget(self.five_reset)
        col.addWidget(self.five_left)
        row.addLayout(col)
        b.addLayout(row)
        self.five_bar = Bar(9)
        b.addWidget(self.five_bar)
        self.five_pred = make_label("", "sub", wrap=True)
        b.addWidget(self.five_pred)
        self.five_local = make_label("", "tiny", wrap=True)
        b.addWidget(self.five_local)
        b.addStretch(1)

        self.week_box, b = make_box()
        head = QHBoxLayout()
        head.addWidget(make_label("本周 · 全部模型", "h"))
        head.addStretch(1)
        self.week_used = make_label("", "sub")
        head.addWidget(self.week_used)
        b.addLayout(head)
        self.week_big = RollLabel(lambda v: f"剩 {v:.0f}%", "big")
        b.addWidget(self.week_big)
        self.week_bar = Bar(9)
        b.addWidget(self.week_bar)
        self.week_reset = make_label("", "sub", wrap=True)
        b.addWidget(self.week_reset)
        self.week_local = make_label("", "tiny", wrap=True)
        b.addWidget(self.week_local)
        self.week_pred = make_label("", "sub", wrap=True)
        b.addWidget(self.week_pred)
        b.addStretch(1)

        lay.addLayout(self.top_grid)

        self.trend_box, b = make_box()
        b.addWidget(make_label("14 天周额度峰值", "h"))
        self.trend = BarChart(lambda v: f"{v:.0f}%")
        b.addWidget(self.trend)
        lay.addWidget(self.trend_box)
        self.trend_box.hide()

        self.other_box, self.other_lay = make_box()
        self.other_box.hide()
        lay.addWidget(self.other_box)

        self.bottom_grid = QGridLayout()
        self.bottom_grid.setContentsMargins(0, 0, 0, 0)
        self.bottom_grid.setHorizontalSpacing(10)
        self.bottom_grid.setVerticalSpacing(10)

        self.money_box, b = make_box()
        b.addWidget(make_label("钱包", "h"))
        self.money_text = make_label("", "sub", wrap=True)
        b.addWidget(self.money_text)
        b.addStretch(1)

        self.mix_box, b = make_box()
        b.addWidget(make_label("本周分布", "h"))
        self.mix_bar = Bar(9)
        b.addWidget(self.mix_bar)
        self.mix_text = make_label("", "sub", wrap=True)
        b.addWidget(self.mix_text)
        b.addStretch(1)

        lay.addLayout(self.bottom_grid)
        lay.addStretch(1)
        self._apply_grid_layout()

    def _apply_grid_layout(self):
        for g in (self.top_grid, self.bottom_grid):
            while g.count():
                g.takeAt(0)
        if self._wide:
            self.top_grid.addWidget(self.five_box, 0, 0)
            self.top_grid.addWidget(self.week_box, 0, 1)
            self.top_grid.setColumnStretch(0, 1)
            self.top_grid.setColumnStretch(1, 1)
            both_bottom = (not self.money_box.isHidden()) and (not self.mix_box.isHidden())
            if both_bottom:
                self.bottom_grid.addWidget(self.money_box, 0, 0)
                self.bottom_grid.addWidget(self.mix_box, 0, 1)
                self.bottom_grid.setColumnStretch(0, 1)
                self.bottom_grid.setColumnStretch(1, 1)
            else:
                self.bottom_grid.addWidget(self.money_box, 0, 0, 1, 2)
                self.bottom_grid.addWidget(self.mix_box, 1, 0, 1, 2)
                self.bottom_grid.setColumnStretch(0, 1)
                self.bottom_grid.setColumnStretch(1, 1)
        else:
            self.top_grid.addWidget(self.five_box, 0, 0)
            self.top_grid.addWidget(self.week_box, 1, 0)
            self.top_grid.setColumnStretch(0, 1)
            self.top_grid.setColumnStretch(1, 0)
            self.bottom_grid.addWidget(self.money_box, 0, 0)
            self.bottom_grid.addWidget(self.mix_box, 1, 0)
            self.bottom_grid.setColumnStretch(0, 1)
            self.bottom_grid.setColumnStretch(1, 0)

    def set_wide(self, wide):
        w = bool(wide)
        if w != self._wide:
            self._wide = w
            self._apply_grid_layout()
            _sync_parent_scroll(self)

    def _on_connect_claude(self):
        fn = getattr(self.pet, "connect_claude_hooks", None) if self.pet is not None else None
        if callable(fn):
            fn()
            self.refresh()

    def _tint(self, key, widget, rgb):
        if self._tints.get(key) != rgb:
            self._tints[key] = rgb
            widget.setStyleSheet("color: rgb(%d, %d, %d);" % tuple(rgb))

    def refresh(self):
        hub = self.hub
        now = time.time()
        q = hub.quota or {}
        five = hub.window("five_hour")
        week = hub.window("seven_day")
        has = bool(hub.windows())
        note = hub.signin_note() if hasattr(hub, "signin_note") else ""
        self.signin.setText("快要重新登录了：" + note if note else "")
        self.signin.setVisible(bool(note))
        self.empty_box.setVisible(not has)
        for w in (self.money_box, self.mix_box):
            w.setVisible(has)
        if not has:
            self.five_box.hide()
            self.week_box.hide()
            self.other_box.hide()
            self.trend_box.hide()
            try:
                from . import install_hooks
                connected = install_hooks.is_hooks_installed()
            except Exception:
                connected = False
            self.empty_connect_btn.setVisible(self.pet is not None and not connected)
            if hub.quota_error:
                self.empty_title.setText(f"✳ {hub.error_short() or '暂时无法读取 Claude 额度'}")
            elif not connected:
                self.empty_title.setText("✳ 还没连接 Claude Code")
            else:
                self.empty_title.setText("✳ 正在获取 Claude 额度…")
            text = hub.stale_note() or (
                f"{hub.quota_error}\n登录 Claude Code 后会自动同步，也可点击下方重试。" if hub.quota_error
                else "点击下方一键连接 Claude Code，或直接发一条消息后这里会自动亮起。"
            )
            old = {w.get("key"): w for w in q.get("windows") or []}
            if old.get("five_hour") or old.get("seven_day"):
                bits = [f"{name} 已用 {old[k]['used']:.0f}%" for k, name in (("five_hour", "5 小时"), ("seven_day", "本周"))
                        if old.get(k)]
                text += "\n\n上次记录：" + "，".join(bits)
            self.empty.setText(text)
            return

        self.five_box.setVisible(five is not None)
        if five is not None:
            used = five["used"]
            remain = max(0.0, 100.0 - used)
            rgb = remain_rgb(remain)
            self.five_big.set_value(remain)
            self._tint("five", self.five_big, rgb)
            used_text = f"已用 {used:.0f}%"
            self.five_used.setText(used_text)
            self.five_bar.set(remain / 100.0, rgb)
            reset = five.get("resets_at")
            if five.get("after_reset"):
                self.five_reset.setText("已重置")
                self.five_left.setText("刷新中…")
            elif reset:
                self.five_reset.setText(f"⏱ {fmt_clock(reset)}")
                self.five_left.setText(f"剩 {fmt_span(reset - now)}")
            else:
                self.five_reset.setText("")
                self.five_left.setText("")
            eta = hub.predict("five_hour")
            if used >= 100:
                pred, role = "⚠ 已用完，等重置", "warn"
            elif eta and reset and eta < reset - now:
                pred, role = f"⚠ 预计 {fmt_span(eta)} 用完（早于重置 {fmt_span(reset - now - eta)}）", "warn"
            elif eta:
                pred, role = "✓ 够用到重置", "good"
            else:
                pred, role = "", "sub"
            self.five_pred.setText(pred)
            self.five_pred.setVisible(bool(pred))
            set_role(self.five_pred, role)
            win = hub.local_window("five_hour")
            per = hub.cost_per_percent()
            bits = []
            if win and win[0]:
                bits.append(f"本机 {fmt_tokens(win[0])} · ≈{fmt_money(win[1])}")
                if per:
                    bits.append(f"1%≈{fmt_money(per)}")
            share = hub.other_share("five_hour")
            if share:
                bits.append(f"本机 {share[0]:.0f}% / 其它 {share[1]:.0f}%")
            if bits:
                self.five_local.setText(" · ".join(bits))
                self.five_local.show()
            else:
                self.five_local.hide()

        self.week_box.setVisible(week is not None)
        if week is not None:
            used = week["used"]
            remain = max(0.0, 100.0 - used)
            rgb = WEEK if remain > 20 else remain_rgb(remain)
            self.week_big.set_value(remain)
            self._tint("week", self.week_big, rgb)
            self.week_used.setText(f"已用 {used:.0f}%")
            self.week_bar.set(remain / 100.0, rgb)
            reset = week.get("resets_at")
            if reset:
                self.week_reset.setText(f"⏱ {fmt_clock(reset)} · {fmt_span(reset - now)}")
            else:
                self.week_reset.setText("已重置，刷新中…" if week.get("after_reset") else "")
            win = hub.local_window("seven_day")
            share = hub.other_share("seven_day")
            wbits = []
            if win and win[0]:
                wbits.append(f"本机 {fmt_tokens(win[0])} · ≈{fmt_money(win[1])}")
                if share:
                    wbits.append(f"本机 {share[0]:.0f}% / 其它 {share[1]:.0f}%")
            self.week_local.setVisible(bool(wbits))
            if wbits:
                self.week_local.setText(" · ".join(wbits))
            weta = hub.predict("seven_day")
            if used >= 100:
                wpred, role = "⚠ 本周已用完", "warn"
            elif weta and reset and weta < reset - now:
                wpred, role = f"⚠ 预计 {fmt_span(weta)} 用完", "warn"
            elif weta:
                wpred, role = "✓ 够用到重置", "good"
            else:
                wpred, role = "", "sub"
            self.week_pred.setText(wpred)
            self.week_pred.setVisible(bool(wpred))
            set_role(self.week_pred, role)

        hist = getattr(hub, "long_history", None)
        days = hist.daily(14) if hist else []
        self.trend_box.setVisible(sum(1 for _, _, w in days if w is not None) >= 2)
        if days:
            vals = [w or 0.0 for _, _, w in days]
            self.trend.set_data(vals, [d[5:].replace("-", "/") for d, _, _ in days],
                                [f"{d}   本周额度最高用到 {w:.0f}%" if w is not None else f"{d}   没有数据"
                                 for d, _, w in days],
                                {i for i in range(len(days)) if (len(days) - 1 - i) % 4 == 0}, len(days) - 1)

        self._fill_others([w for w in hub.windows() if w["key"] not in ("five_hour", "seven_day")])

        lines = []
        for m in q.get("money") or []:
            s = f"{m['label']}：{fmt_money(m['remaining'])} / {fmt_money(m['limit'])}"
            if m.get("resets_at"):
                s += f"（{fmt_clock(m['resets_at'])} 到期）"
            lines.append(s)
        ex = q.get("extra") or {}
        if ex.get("enabled"):
            s = "额外用量：已开"
            if ex.get("used") is not None:
                s += f" · 本月 {fmt_money(ex['used'])}"
            if ex.get("limit"):
                s += f" / {fmt_money(ex['limit'])}"
            if ex.get("reached"):
                s += "（已达上限）"
        else:
            s = "额外用量：已关"
        lines.append(s)
        self.money_text.setText("\n".join(lines))

        mix = q.get("breakdown") or []
        self.mix_box.setVisible(bool(mix))
        if mix:
            self.mix_bar.set_segments([(pct / 100.0, MIX_RGB.get(name, (200, 180, 190))) for name, pct in mix])
            self.mix_text.setText("   ".join(f"{name} {pct:.0f}%" for name, pct in mix))
        if self._wide:
            self._apply_grid_layout()

    def _fill_others(self, wins):
        keys = tuple(w["key"] for w in wins)
        if keys != self._other_keys:
            self._other_keys = keys
            clear_layout(self.other_lay)
            self._other_rows = {}
            if wins:
                self.other_lay.addWidget(make_label("分模型 / 分产品的限额", "h"))
            for w in wins:
                top = QHBoxLayout()
                top.addWidget(make_label(w["label"], "sub"))
                top.addStretch(1)
                val = make_label("", "sub")
                top.addWidget(val)
                self.other_lay.addLayout(top)
                bar = Bar(6)
                self.other_lay.addWidget(bar)
                self._other_rows[w["key"]] = (val, bar)
        self.other_box.setVisible(bool(wins))
        for w in wins:
            val, bar = self._other_rows[w["key"]]
            remain = max(0.0, 100.0 - w["used"])
            text = f"已用 {w['used']:.0f}%"
            if w.get("resets_at"):
                text += f" · {fmt_clock(w['resets_at'])} 重置"
            val.setText(text)
            bar.set(remain / 100.0, remain_rgb(remain))


# ---------------------------------------------------------------------------
# 用量统计
# ---------------------------------------------------------------------------

class StatsPage(QWidget):
    RANGES = (("r1", "今天"), ("r7", "近 7 天"), ("r30", "近 30 天"), ("rmonth", "本月"), ("rall", "全部"))
    LOCAL = (("prompts", "你发的消息"), ("turns", "完成的回合"), ("tools", "工具调用"), ("edits", "改文件"),
             ("waits", "等你确认"), ("approvals", "在桌宠上审批"), ("errors", "报错"))

    def __init__(self, hub, pet):
        super().__init__()
        self.hub = hub
        self.pet = pet
        self.range = "r1"
        self._key = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        row = QHBoxLayout()
        row.setSpacing(4)
        self.group = QButtonGroup(self)
        for i, (_, text) in enumerate(self.RANGES):
            btn = QPushButton(text)
            btn.setObjectName("tab")
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            btn.setCursor(Qt.PointingHandCursor)
            self.group.addButton(btn, i)
            row.addWidget(btn)
        row.addStretch(1)
        self.unified_btn = QPushButton("📊 统一")
        self.unified_btn.setObjectName("smallBtn")
        self.unified_btn.setToolTip("打开跨平台统一统计看板")
        self.unified_btn.setCursor(Qt.PointingHandCursor)
        self.unified_btn.clicked.connect(self._open_unified)
        row.addWidget(self.unified_btn)
        self.group.idClicked.connect(self._pick)
        lay.addLayout(row)

        self.loading = make_label("正在扫描对话记录…", "sub", wrap=True)
        lay.addWidget(self.loading)

        self.head, b = make_box()
        b.addWidget(make_label("API 估值", "sub"))
        self.money = RollLabel(fmt_money, "big")
        b.addWidget(self.money)
        self.extra = make_label("", "sub", wrap=True)      # 人民币、未计价、订阅回本
        b.addWidget(self.extra)
        self.totals = make_label("", "sub", wrap=True)
        b.addWidget(self.totals)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(0)
        self.tok = {}
        for col, (key, text) in enumerate((("in", "输入"), ("out", "输出"), ("cw", "缓存写"), ("cr", "缓存读"))):
            v = make_label("0", "h")
            v.setAlignment(Qt.AlignCenter)
            t = make_label(text, "tiny")
            t.setAlignment(Qt.AlignCenter)
            grid.addWidget(v, 0, col)
            grid.addWidget(t, 1, col)
            self.tok[key] = v
        b.addLayout(grid)
        lay.addWidget(self.head)

        self.chart_box, b = make_box()
        self.chart_title = make_label("", "h")
        b.addWidget(self.chart_title)
        self.chart = BarChart()
        b.addWidget(self.chart)
        lay.addWidget(self.chart_box)

        self.heat_box, b = make_box()
        self.heat_title = make_label("年活跃度", "h")
        b.addWidget(self.heat_title)
        self.heat = Heatmap()
        b.addWidget(self.heat)
        lay.addWidget(self.heat_box)

        self.model_box, self.model_lay = make_box()
        lay.addWidget(self.model_box)
        self.proj_box, self.proj_lay = make_box()
        lay.addWidget(self.proj_box)
        self.sess_box, self.sess_lay = make_box()
        lay.addWidget(self.sess_box)

        self.price_box, self.price_lay = make_box()
        lay.addWidget(self.price_box)

        self.money_box, b = make_box()
        b.addWidget(make_label("订阅与汇率", "h"))
        st = getattr(pet, "settings", None)
        row2 = QHBoxLayout()
        row2.addWidget(make_label("月费 $", "sub"))
        self.fee = QDoubleSpinBox()
        self.fee.setRange(0, 10000)
        self.fee.setDecimals(0)
        self.fee.setSpecialValueText("不填")
        self.fee.setValue(float(st.value("sub_fee_usd", 0) or 0) if st else 0)
        row2.addWidget(self.fee)
        row2.addSpacing(8)
        row2.addWidget(make_label("1 USD = ¥", "sub"))
        self.rate = QDoubleSpinBox()
        self.rate.setRange(0, 100)
        self.rate.setDecimals(2)
        self.rate.setSingleStep(0.05)
        self.rate.setSpecialValueText("不换算")
        self.rate.setValue(float(st.value("usd_cny", 0) or 0) if st else 0)
        row2.addWidget(self.rate)
        row2.addStretch(1)
        b.addLayout(row2)
        self.fee.valueChanged.connect(lambda v: self._save_setting("sub_fee_usd", v))
        self.rate.valueChanged.connect(lambda v: self._save_setting("usd_cny", v))
        lay.addWidget(self.money_box)

        self.keep_hint = make_label("", "tiny", wrap=True)
        lay.addWidget(self.keep_hint)

        self.local_box, b = make_box()
        b.addWidget(make_label("今日桌宠记录", "h"))
        self.local_text = make_label("", "sub", wrap=True)
        b.addWidget(self.local_text)
        lay.addWidget(self.local_box)

        lay.addWidget(make_label("按 API 标价估算（非实际扣费）· 价格表支持自定义", "tiny", wrap=True))
        lay.addStretch(1)

    def _open_unified(self):
        panel = getattr(self.pet, "panel", None)
        if panel is not None and hasattr(panel, "show_dashboard"):
            panel.show_dashboard()

    def _pick(self, idx):
        self.range = self.RANGES[idx][0]
        self._key = None
        self.refresh()

    def _save_setting(self, key, value):
        st = getattr(self.pet, "settings", None)
        if st is not None:
            st.setValue(key, float(value))
        self._key = None
        self.refresh()

    def _extra_text(self, s):
        parts = []
        rate = self.rate.value()
        if rate > 0:
            parts.append(fmt_cny(s.get("cost", 0.0), rate))
        if s.get("unpriced"):
            parts.append(f"另有 {fmt_tokens(s['unpriced'])} tokens 未计价（价格表里没有这个模型）")
        fee = self.fee.value()
        if fee > 0 and self.range == "rmonth":
            times = s.get("cost", 0.0) / fee
            parts.append(f"本月相当于订阅费的 {times:.1f} 倍" + ("，已经回本" if times >= 1 else ""))
        elif fee > 0 and self.range == "r30":
            parts.append(f"近 30 天相当于一个月订阅费的 {s.get('cost', 0.0) / fee:.1f} 倍")
        return " · ".join(parts)

    def refresh(self):
        snap = self.hub.local or {}
        ready = bool(snap.get("ready"))
        self.loading.setVisible(not ready)
        for w in (self.head, self.chart_box, self.model_box, self.proj_box, self.sess_box, self.heat_box,
                  self.price_box, self.money_box):
            w.setVisible(ready)
        stats = getattr(self.pet, "stats", {}) or {}
        # These old hook counters combine both providers. Do not label them Claude statistics.
        self.local_box.hide()
        parts = [f"{label} {stats.get(k, 0)}" for k, label in self.LOCAL]
        work = int(stats.get("work_s", 0) or 0)
        if work:
            parts.append(f"Claude 干活 {fmt_span(work)}")
        self.local_text.setText("，".join(parts))
        if not ready:
            return
        key = (snap.get("at"), self.range, self.pet.privacy)
        if key == self._key:
            return
        self._key = key
        s = snap.get(self.range) or {}
        self.money.set_value(s.get("cost", 0.0))
        extra = self._extra_text(s)
        self.extra.setText(extra)
        self.extra.setVisible(bool(extra))
        hit = s.get("cache_hit")
        hit_text = f" · 缓存命中 {hit * 100:.0f}%" if hit is not None else ""
        since = f" · 从 {s['since']} 起" if s.get("since") else ""
        totals = (f"{fmt_tokens(s.get('tokens', 0))} tokens · {s.get('msgs', 0)} 条回复 · "
                  f"{s.get('nsessions', 0)} 个会话{hit_text}{since}")
        devices = s.get("devices") or []
        if len(devices) > 1:        # 接了别的电脑的记录，就分开列出每台各用了多少
            totals += "\n" + "　".join(f"{name} {fmt_money(c)}（{fmt_tokens(t)}）" for name, c, t in devices)
        self.totals.setText(totals)
        for k, lab in self.tok.items():
            lab.setText(fmt_tokens(s.get(k, 0)))
        if self.range == "r1":
            hours = s.get("hours") or [0.0] * 24
            htok = s.get("htok") or [0] * 24
            self.chart_title.setText("今天每小时（按 API 价）")
            self.chart.set_data(hours, [str(h) for h in range(24)],
                                [f"{h}:00–{h}:59   {fmt_money(hours[h])} · {fmt_tokens(htok[h])} tokens" for h in range(24)],
                                {0, 6, 12, 18, 23}, time.localtime().tm_hour)
        else:
            series = s.get("series") or []
            n = len(series)
            ticks = set(range(n)) if n <= 7 else {i for i in range(n) if (n - 1 - i) % 5 == 0}
            self.chart_title.setText("最近 90 天每天（按 API 价）" if self.range == "rall" and n >= 90
                                     else "每天（按 API 价）")
            self.chart.set_data([c for _, c, _ in series], [d[5:].replace("-", "/") for d, _, _ in series],
                                [f"{d}   {fmt_money(c)} · {fmt_tokens(t)} tokens" for d, c, t in series], ticks, n - 1)
        self._fill_models(s.get("models") or [], s.get("cost", 0.0))
        self._fill_projects(s.get("projects") or [], s.get("cost", 0.0))
        self._fill_sessions(s.get("sessions") or [])
        act = snap.get("activity") or {}
        self.heat.set_days(act.get("days") or [])
        self.heat_title.setText(f"年活跃度 · 连 {act.get('streak', 0)} 天 · 最长 {act.get('best', 0)} 天 · 共 {act.get('active', 0)} 天")
        self._fill_prices(snap.get("prices") or [])
        keep = int(snap.get("cleanup_days") or 30)
        self.keep_hint.setText(f"日汇总已永久归档 · Claude 原始日志保留 {keep} 天")

    def _fill_models(self, models, total):
        clear_layout(self.model_lay)
        self.model_lay.addWidget(make_label("按模型", "h"))
        if not models:
            self.model_lay.addWidget(make_label("这段时间没有记录", "sub"))
            return
        for i, (name, cost, tokens, msgs) in enumerate(models[:6]):
            share = cost / total if total > 0 else 0.0
            top = QHBoxLayout()
            top.addWidget(make_label(name, "sub"))
            top.addStretch(1)
            top.addWidget(make_label(f"{fmt_money(cost)} · {share * 100:.0f}% · {msgs} 条", "sub"))
            self.model_lay.addLayout(top)
            bar = Bar(6)
            bar.set(share, MODEL_RGB[i % len(MODEL_RGB)])
            self.model_lay.addWidget(bar)

    def _fill_projects(self, projects, total):
        clear_layout(self.proj_lay)
        self.proj_lay.addWidget(make_label("按项目（文件夹）", "h"))
        if not projects:
            self.proj_lay.addWidget(make_label("这段时间没有记录", "sub"))
            return
        private = getattr(self.pet, 'privacy', False)
        for i, (name, cost, tokens) in enumerate(projects[:5]):
            share = cost / total if total > 0 else 0.0
            top = QHBoxLayout()
            top.addWidget(make_label(f"项目 {i + 1}" if private else clip(name, 22), "sub"))
            top.addStretch(1)
            top.addWidget(make_label(f"{fmt_money(cost)} · {fmt_tokens(tokens)}", "sub"))
            self.proj_lay.addLayout(top)
            bar = Bar(6)
            bar.set(share, MODEL_RGB[(i + 1) % len(MODEL_RGB)])
            self.proj_lay.addWidget(bar)

    def _fill_sessions(self, sessions):
        clear_layout(self.sess_lay)
        self.sess_lay.addWidget(make_label("最费的会话（点一下看明细）", "h"))
        if not sessions:
            self.sess_lay.addWidget(make_label("这段时间没有记录", "sub"))
            return
        private = getattr(self.pet, 'privacy', False)
        for sid, title, cost, tokens in sessions[:5]:
            row = QHBoxLayout()
            name = QPushButton('Claude 会话' if private else clip(title, 22))
            name.setObjectName("tab")
            name.setCursor(Qt.PointingHandCursor)
            name.setToolTip('' if private else title)
            name.clicked.connect(lambda _=False, sid=sid: self.show_session(sid))
            row.addWidget(name)
            row.addStretch(1)
            row.addWidget(make_label(f"{fmt_money(cost)} · {fmt_tokens(tokens)}", "sub"))
            self.sess_lay.addLayout(row)

    def session_text(self, sid):
        d = ((self.hub.local or {}).get("detail") or {}).get(sid)
        if not d:
            return "这个会话的明细还没算好，过半分钟再点一下。"
        private = getattr(self.pet, 'privacy', False)
        lines = [f"标题：{'（隐私模式下不显示）' if private else d['title']}"]
        if d.get("project") and not private:
            lines.append(f"项目：{d['project']}")
        lines.append(f"一共：{fmt_tokens(d['tokens'])} tokens · 按 API 价 {fmt_money(d['cost'])}")
        if d.get("days"):
            lines.append("")
            lines.append("每天：")
            for day, cost, tok in d["days"]:
                lines.append(f"  {day}   {fmt_money(cost)} · {fmt_tokens(tok)} tokens")
        return "\n".join(lines)

    def show_session(self, sid):
        QMessageBox.information(self, "会话明细", self.session_text(sid))

    def _fill_prices(self, rows):
        clear_layout(self.price_lay)
        self.price_lay.addWidget(make_label("价格表（每百万 token，美元：输入 / 输出 / 缓存读）", "h"))
        if not rows:
            self.price_lay.addWidget(make_label("还没读到任何模型", "sub"))
            return
        for key, pretty, price, custom in rows[:12]:
            row = QHBoxLayout()
            row.addWidget(make_label(pretty, "sub"))
            row.addStretch(1)
            text = "未计价" if not price else " / ".join(f"{x:g}" for x in price[:3])
            row.addWidget(make_label(text + ("（你改过）" if custom else ""), "warn" if not price else "sub"))
            btn = QPushButton("改")
            btn.setObjectName("tab")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key, p=pretty, pr=price: self.edit_price(k, p, pr))
            row.addWidget(btn)
            self.price_lay.addLayout(row)
        self.price_lay.addWidget(make_label("改了只影响以后的回复，之前算过的不重算。", "tiny", wrap=True))

    def edit_price(self, key, pretty, price):
        cur = " ".join(f"{x:g}" for x in (price or [])[:3])
        text, ok = QInputDialog.getText(self, f"改 {pretty} 的价格",
                                        "每百万 token 多少美元：输入 输出 缓存读（空格隔开）。\n清空 = 恢复默认。",
                                        text=cur)
        if not ok:
            return
        price = parse_price_text(text)
        if price is False:
            QMessageBox.warning(self, "没看懂", "要填三个数字，比如：3 15 0.3")
            return
        setter = getattr(self.hub, "set_price", None)
        if setter:
            setter(key, price)
        self._key = None


# ---------------------------------------------------------------------------
# 会话
# ---------------------------------------------------------------------------

class SessionRow(QFrame):
    def __init__(self, s, pet):
        super().__init__()
        self.setObjectName("row")
        self.sid = s.id
        self.pet = pet
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("点一下把这个会话的窗口叫到前面")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(3)
        top = QHBoxLayout()
        dot = QLabel("●")
        dot.setStyleSheet("color: rgb(%d, %d, %d); font-size: 12px;" % STATE_RGB.get(s.color_key(), (190, 180, 186)))
        top.addWidget(dot)
        provider = "Codex" if s.provider == "codex" else "Claude"
        top.addWidget(make_label(f"{provider} · {clip(s.name(), 18)}", "h"))
        top.addStretch(1)
        top.addWidget(make_label(s.status_text(), "sub"))
        lay.addLayout(top)
        act = s.activity_text(pet.privacy)
        if act:
            lay.addWidget(make_label(act, "sub", wrap=True))
        facts = s.facts()
        if facts:
            lay.addWidget(make_label(facts, "tiny", wrap=True))
        if s.unseen and s.last_message and not pet.privacy:
            lay.addWidget(make_label("“" + clip(s.last_message, 70) + "”", "tiny", wrap=True))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.pet.focus_session(self.sid)
            event.accept()


class SessionsPage(QWidget):
    def __init__(self, pet, provider='claude'):
        super().__init__()
        self.pet = pet
        self.provider = provider
        self._sig = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.list_lay = QVBoxLayout()
        self.list_lay.setSpacing(8)
        lay.addLayout(self.list_lay)
        self.widget_box, self.widget_lay = make_box()
        lay.addWidget(self.widget_box)
        note='只列出 Claude 会话。点一个会话打开原窗口；需要确认时仍可用桌宠的确认卡片。'
        if provider=='codex':
            note='只列出 Codex 会话。需要确认时请回原窗口处理。'
        lay.addWidget(make_label(note, "tiny", wrap=True))
        lay.addStretch(1)

    def refresh(self):
        pet = self.pet
        sessions = [s for s in pet.tracker.ordered() if s.provider == self.provider]
        sig = tuple((s.id, s.state, s.activity, s.status_text(), s.facts(), s.unseen, s.last_message[:24])
                    for s in sessions) + (pet.privacy,)
        wsig = tuple((w["id"], w["title"], w["value"]) for w in pet.widgets.values())
        if (sig, wsig) == self._sig:
            return
        self._sig = (sig, wsig)
        clear_layout(self.list_lay)
        if not sessions:
            name='Codex' if self.provider=='codex' else 'Claude'
            self.list_lay.addWidget(make_label(f"现在没有 {name} 会话在跑。新开一个会话，或者在已有会话里发条消息，"
                                               "这里就会出现。", "sub", wrap=True))
        for s in sessions:
            self.list_lay.addWidget(SessionRow(s, pet))
        clear_layout(self.widget_lay)
        self.widget_box.setVisible(bool(pet.widgets) and self.provider=='claude')
        if pet.widgets and self.provider=='claude':
            self.widget_lay.addWidget(make_label("小组件", "h"))
            for w in pet.widgets.values():
                row = QHBoxLayout()
                row.addWidget(make_label(clip(w["title"], 16), "sub"))
                row.addStretch(1)
                val = make_label(clip(w["value"], 30), "h")
                val.setToolTip(f"{fmt_ago(w['at'])}更新")
                row.addWidget(val)
                self.widget_lay.addLayout(row)


# ---------------------------------------------------------------------------
# 电脑
# ---------------------------------------------------------------------------

class CodexPage(QWidget):
    def __init__(self, pet):
        super().__init__()
        self.pet = pet
        self._wide = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.info = make_label("", "sub", wrap=True)
        lay.addWidget(self.info)
        self.win_grid = QGridLayout()
        self.win_grid.setContentsMargins(0, 0, 0, 0)
        self.win_grid.setHorizontalSpacing(10)
        self.win_grid.setVerticalSpacing(10)
        self.rows = {}
        self._win_boxes = []
        for key, label in (("five_hour", "5 小时窗口"), ("seven_day", "每周额度")):
            box, col = make_box()
            col.addWidget(make_label(label, "h"))
            value = make_label("等待 Codex 用量记录", "mid")
            col.addWidget(value)
            bar = Bar(9)
            col.addWidget(bar)
            note = make_label("", "tiny", wrap=True)
            col.addWidget(note)
            col.addStretch(1)
            self._win_boxes.append(box)
            self.rows[key] = value, bar, note
        lay.addLayout(self.win_grid)
        box, col = make_box()
        col.addWidget(make_label("活跃会话", "h"))
        self.tokens = make_label("", "sub", wrap=True)
        col.addWidget(self.tokens)
        lay.addWidget(box)
        lay.addWidget(make_label("2 分钟轮询账户额度 · 显示实际 Token 数", "tiny", wrap=True))
        lay.addStretch(1)
        self._apply_grid_layout()

    def _apply_grid_layout(self):
        while self.win_grid.count():
            self.win_grid.takeAt(0)
        if self._wide and len(self._win_boxes) >= 2:
            self.win_grid.addWidget(self._win_boxes[0], 0, 0)
            self.win_grid.addWidget(self._win_boxes[1], 0, 1)
            self.win_grid.setColumnStretch(0, 1)
            self.win_grid.setColumnStretch(1, 1)
        else:
            for idx, box in enumerate(self._win_boxes):
                self.win_grid.addWidget(box, idx, 0)
            self.win_grid.setColumnStretch(0, 1)
            self.win_grid.setColumnStretch(1, 0)

    def set_wide(self, wide):
        w = bool(wide)
        if w != self._wide:
            self._wide = w
            self._apply_grid_layout()
            _sync_parent_scroll(self)

    def refresh(self):
        hub = self.pet.codex
        plan = (hub.quota or {}).get('plan')
        self.info.setText(('Codex · ' + plan.capitalize() if plan else 'Codex') + '  ·  ' +
                          (hub.error or hub.quota_status()))
        for key, (value, bar, note) in self.rows.items():
            w = hub.window(key)
            if not w:
                value.setText('等待数据')
                bar.set(0, MUTED)
                note.setText(hub.quota_error or '查询中，可点 ↻ 刷新')
                continue
            remain = max(0., 100. - w['used'])
            cached = '（缓存）' if w.get('expired') or w.get('stale') else ''
            value.setText(f"剩 {remain:.0f}% · 已用 {w['used']:.0f}%{cached}")
            bar.set(remain / 100., remain_rgb(remain))
            reset = w.get('resets_at')
            text = f'⏱ {fmt_clock(reset)}' if reset else '无重置时间'
            if w.get('expired'):
                text += ' · 已过期，等刷新'
            elif w.get('stale'):
                text += ' · 数据较旧'
            elif reset:
                text += f' · 剩 {fmt_span(reset - time.time())}'
            note.setText(text)
        lines = []
        for s in self.pet.tracker.ordered():
            if s.provider != 'codex':
                continue
            title = '会话' if self.pet.privacy else clip(s.name(), 22)
            total = s.tokens.get('total_tokens') or 0
            inp = s.tokens.get('input_tokens') or 0
            cached = s.tokens.get('cached_input_tokens') or 0
            hit = f" ({cached / inp * 100:.0f}%)" if inp > 0 else ""
            lines.append(f'{title} · {fmt_tokens(total)} tok\n缓存 {fmt_tokens(cached)}{hit} · 本轮 {fmt_tokens(s.turn_tokens)}')
        self.tokens.setText('\n\n'.join(lines) or '无活跃 Codex 会话')


class CodexStatsPage(QWidget):
    RANGES = (("r1", "今日"), ("r7", "7天"), ("r30", "30天"), ("rmonth", "本月"), ("rall", "全部"))

    def __init__(self, hub, pet):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Minimum)
        self.hub, self.pet = hub, pet
        self.range='r1'
        self._key=None
        lay=QVBoxLayout(self)
        lay.setContentsMargins(0,0,0,0)
        lay.setSpacing(10)
        row=QHBoxLayout()
        row.setSpacing(4)
        self.group=QButtonGroup(self)
        for i,(_,text) in enumerate(self.RANGES):
            b=QPushButton(text)
            b.setObjectName('tab')
            b.setCheckable(True)
            b.setChecked(i==0)
            b.setCursor(Qt.PointingHandCursor)
            self.group.addButton(b,i)
            row.addWidget(b)
        row.addStretch(1)
        self.unified_btn = QPushButton("📊 统一")
        self.unified_btn.setObjectName("smallBtn")
        self.unified_btn.setToolTip("打开跨平台统一统计看板")
        self.unified_btn.setCursor(Qt.PointingHandCursor)
        self.unified_btn.clicked.connect(self._open_unified)
        row.addWidget(self.unified_btn)
        self.group.idClicked.connect(self._pick)
        lay.addLayout(row)
        self.loading=make_label('正在整理 Codex 记录…','sub',wrap=True)
        lay.addWidget(self.loading)
        self.head,col=make_box()
        col.addWidget(make_label('Codex Token 用量','sub'))
        self.total=RollLabel(fmt_tokens,'big')
        col.addWidget(self.total)
        self.details=make_label('','sub',wrap=True)
        self.details.setMinimumHeight(42)
        col.addWidget(self.details)
        lay.addWidget(self.head)
        self.chart_box,col=make_box()
        self.chart_title=make_label('','h')
        col.addWidget(self.chart_title)
        self.chart=BarChart(lambda n:fmt_tokens(n)+' tok')
        col.addWidget(self.chart)
        self.chart_box.setMinimumHeight(165)
        lay.addWidget(self.chart_box)
        self.models,self.models_lay=make_box()
        lay.addWidget(self.models)
        self.sessions,self.sessions_lay=make_box()
        lay.addWidget(self.sessions)
        lay.addWidget(make_label('仅统计 Codex 本机记录 · 输入含缓存 · 输出含思考（不重复计数）','tiny',wrap=True))
        lay.addStretch(1)

    def _open_unified(self):
        panel = getattr(self.pet, "panel", None)
        if panel is not None and hasattr(panel, "show_dashboard"):
            panel.show_dashboard()

    def _pick(self,idx):
        self.range=self.RANGES[idx][0]
        self._key=None
        self.refresh()

    def refresh(self):
        snap=self.hub.local or {}
        ready=bool(snap.get('ready'))
        self.loading.setVisible(not ready)
        for w in (self.head,self.chart_box,self.models,self.sessions):
            w.setVisible(ready)
        if not ready:
            return
        key=(snap.get('at'),self.range,self.pet.privacy)
        if key==self._key:
            return
        self._key=key
        s=snap.get(self.range) or {}
        self.total.set_value(s.get('tokens',0))
        self.details.setText(f"{s.get('msgs',0)} 次响应 · {s.get('nsessions',0)} 个用量会话\n"
                             f"输入 {fmt_tokens(s.get('in',0))} · 输出 {fmt_tokens(s.get('out',0))}\n"
                             f"其中缓存 {fmt_tokens(s.get('cached',0))} · 思考 {fmt_tokens(s.get('reasoning',0))}")
        if self.range=='r1':
            values=s.get('hours') or [0]*24
            self.chart_title.setText('今天每小时（tokens）')
            self.chart.set_data(values,[str(h) for h in range(24)],
                [f'{h}:00–{h}:59 · {fmt_tokens(v)} tokens' for h,v in enumerate(values)],
                {0,6,12,18,23},time.localtime().tm_hour)
        else:
            series=s.get('series') or []
            n=len(series)
            ticks=set(range(n)) if n<=7 else {i for i in range(n) if (n-1-i)%5==0}
            self.chart_title.setText('每天（tokens）')
            self.chart.set_data([v for _,v in series],[d[5:].replace('-','/') for d,_ in series],
                                 [f'{d} · {fmt_tokens(v)} tokens' for d,v in series],ticks,n-1)
        clear_layout(self.models_lay)
        self.models_lay.addWidget(make_label('按模型','h'))
        for i,(model,tokens,count) in enumerate(s.get('models') or []):
            self.models_lay.addWidget(make_label(f'{model} · {fmt_tokens(tokens)} tokens · {count} 次','sub',wrap=True))
            bar=Bar(5)
            bar.set(tokens/max(s.get('tokens',0),1),MODEL_RGB[i%len(MODEL_RGB)])
            self.models_lay.addWidget(bar)
        clear_layout(self.sessions_lay)
        self.sessions_lay.addWidget(make_label('用量最多的会话','h'))
        for _,title,tokens,count in s.get('sessions') or []:
            title='Codex 会话' if self.pet.privacy else clip(title,25)
            self.sessions_lay.addWidget(make_label(f'{title}\n{fmt_tokens(tokens)} tokens · {count} 次响应','sub',wrap=True))


class RingGauge(QWidget):
    """紧凑圆形环形进度表：中心直出百分比，图文直觉强于长文字。"""

    def __init__(self, size=48):
        super().__init__()
        self.setFixedSize(size, size)
        self._frac = 0.0
        self._rgb = GOOD
        self._label = "0%"

    def set(self, frac, rgb, label=None):
        self._frac = max(0.0, min(1.0, float(frac or 0.0)))
        self._rgb = rgb
        self._label = f"{self._frac * 100:.0f}%" if label is None else str(label)
        self.update()

    def paintEvent(self, _e):
        from PySide6.QtGui import QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        r = QRectF(5, 5, w - 10, h - 10)
        pal = palette()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(*pal["bar_bg"]), 5.0, Qt.SolidLine, Qt.RoundCap))
        p.drawEllipse(r)
        if self._frac > 0.005:
            p.setPen(QPen(QColor(*self._rgb), 5.0, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(r, 90 * 16, int(-round(360 * 16 * self._frac)))
        f = QFont()
        f.setFamilies(FONT_FAMILIES)
        f.setPixelSize(11)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(*pal["ink"]))
        p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, self._label)


class MiniSparkline(QWidget):
    """迷你实时趋势折线（用于 CPU / 网速）。"""

    def __init__(self, rgb=ROSE, height=22, max_points=24):
        super().__init__()
        self.setFixedHeight(height)
        self._rgb = rgb
        self._max_points = max_points
        self._pts = []

    def push(self, val, rgb=None):
        self._pts.append(max(0.0, float(val or 0.0)))
        if len(self._pts) > self._max_points:
            self._pts = self._pts[-self._max_points:]
        if rgb is not None:
            self._rgb = rgb
        self.update()

    def paintEvent(self, _e):
        from PySide6.QtGui import QPen
        if len(self._pts) < 2:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        peak = max(1.0, max(self._pts))
        step = w / max(1, self._max_points - 1)
        offset = (self._max_points - len(self._pts)) * step
        line = QPainterPath()
        fill = QPainterPath()
        for i, v in enumerate(self._pts):
            x = offset + i * step
            y = h - 2.0 - (v / peak) * (h - 5.0)
            if i == 0:
                line.moveTo(x, y)
                fill.moveTo(x, h)
                fill.lineTo(x, y)
            else:
                line.lineTo(x, y)
                fill.lineTo(x, y)
        fill.lineTo(offset + (len(self._pts) - 1) * step, h)
        fill.closeSubpath()
        p.fillPath(fill, QColor(self._rgb[0], self._rgb[1], self._rgb[2], 36))
        p.setPen(QPen(QColor(*self._rgb), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(line)


class SystemPage(QWidget):
    """2 列图文可视化硬件仪表盘（环形表 + 实时折线 + 精简数字）。"""

    ROWS = (
        ("cpu", "⚡", "CPU"),
        ("mem", "▤", "内存"),
        ("gpu", "◈", "显卡"),
        ("vram", "▦", "显存"),
        ("disk", "⛁", "系统盘"),
        ("battery", "⚡", "电池"),
    )

    def __init__(self, info):
        super().__init__()
        self.info = info
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.wait = make_label("正在读取……", "sub")
        lay.addWidget(self.wait)

        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(8)
        self.tiles = {}
        for key, icon, title in self.ROWS:
            box, b = make_box()
            b.setContentsMargins(10, 8, 10, 8)
            head = QHBoxLayout()
            head.setSpacing(4)
            head.addWidget(make_label(f"{icon} {title}", "h"))
            head.addStretch(1)
            badge = make_label("", "tiny")
            head.addWidget(badge)
            b.addLayout(head)

            body = QHBoxLayout()
            body.setSpacing(8)
            ring = RingGauge(46)
            body.addWidget(ring)
            right = QVBoxLayout()
            right.setSpacing(2)
            val = make_label("", "sub", wrap=True)
            note = make_label("", "tiny", wrap=True)
            note.hide()
            right.addWidget(val)
            right.addWidget(note)
            spark = MiniSparkline(GOOD, height=20) if key == "cpu" else None
            if spark is not None:
                right.addWidget(spark)
            right.addStretch(1)
            body.addLayout(right, 1)
            b.addLayout(body)
            box.hide()
            self.tiles[key] = (box, ring, val, note, badge, spark)
        lay.addLayout(self.grid)

        # 网络卡片（全宽 + 实时吞吐折线 + 开机时长角标）
        self.net_box, nb = make_box()
        nb.setContentsMargins(12, 8, 12, 8)
        nh = QHBoxLayout()
        nh.setSpacing(6)
        nh.addWidget(make_label("⇅ 网络", "h"))
        self.net = make_label("", "sub")
        nh.addWidget(self.net)
        nh.addStretch(1)
        self.misc = make_label("", "tiny")
        nh.addWidget(self.misc)
        nb.addLayout(nh)
        self.net_spark = MiniSparkline(WEEK, height=24)
        nb.addWidget(self.net_spark)
        self.net_box.hide()
        lay.addWidget(self.net_box)
        lay.addStretch(1)

    @staticmethod
    def _short_gpu(name):
        s = str(name or "").strip()
        for prefix in ("NVIDIA GeForce ", "AMD Radeon ", "Intel(R) "):
            if s.startswith(prefix):
                s = s[len(prefix):]
        return s

    @staticmethod
    def _short_gb(b):
        return f"{b / (1024 ** 3):.1f}G"

    def _set(self, key, pct, text, note="", badge="", rgb=None):
        box, ring, val, lab, bdg, spark = self.tiles[key]
        if pct is None:
            box.hide()
            return False
        color = rgb or load_rgb(pct)
        ring.set(pct / 100.0, color)
        val.setText(text)
        bdg.setText(badge)
        lab.setText(note)
        lab.setVisible(bool(note))
        if spark is not None:
            spark.push(pct, color)
        box.show()
        return True

    def refresh(self):
        d = self.info.data or {}
        self.wait.setVisible(not d)
        if not d:
            return
        shown = []
        cpu = d.get("cpu")
        if self._set("cpu", cpu, "实时负载" if cpu is not None else ""):
            shown.append("cpu")
        mem = d.get("mem")
        if self._set("mem", mem[2] if mem else None,
                     f"{self._short_gb(mem[0])}\n/ {self._short_gb(mem[1])}" if mem else ""):
            shown.append("mem")
        gpu = d.get("gpu")
        if gpu:
            if self._set("gpu", gpu["util"], self._short_gpu(gpu["name"]),
                         badge=f"{gpu['temp']:.0f}°C"):
                shown.append("gpu")
            vram_pct = 100.0 * gpu["mem_used"] / max(1.0, gpu["mem_total"])
            if self._set("vram", vram_pct,
                         f"{gpu['mem_used'] / 1024:.1f}G\n/ {gpu['mem_total'] / 1024:.1f}G"):
                shown.append("vram")
        else:
            self._set("gpu", None, "")
            self._set("vram", None, "")
        disk = d.get("disk")
        if self._set("disk", disk[2] if disk else None,
                     f"{self._short_gb(disk[0])}\n/ {self._short_gb(disk[1])}" if disk else "",
                     badge=(disk[3] if disk else "")):
            shown.append("disk")
        bat = d.get("battery")
        if bat:
            pct, plugged, secs = bat
            note = fmt_span(secs) if (not plugged and secs and 0 < secs < 10 ** 7) else ("充电中" if plugged else "")
            if self._set("battery", pct, note or "电量", rgb=remain_rgb(pct)):
                shown.append("battery")
        else:
            self._set("battery", None, "")

        # 按可见项紧凑排成 2 列，奇数项末格自动占满两列保持左右对称
        while self.grid.count():
            self.grid.takeAt(0)
        for idx, key in enumerate(shown):
            span = 2 if (idx == len(shown) - 1 and len(shown) % 2 == 1) else 1
            self.grid.addWidget(self.tiles[key][0], idx // 2, idx % 2, 1, span)

        net = d.get("net")
        boot = d.get("boot")
        self.net_box.setVisible(net is not None or boot is not None)
        if net:
            self.net.setText(f"↑ {fmt_bytes(net[0])}/s   ↓ {fmt_bytes(net[1])}/s")
            self.net_spark.push(float(net[0]) + float(net[1]), WEEK)
        else:
            self.net.setText("")
        self.misc.setText(f"⏱ {fmt_span(time.time() - boot)}" if boot else "")


# ---------------------------------------------------------------------------
# 面板本体
# ---------------------------------------------------------------------------

class DevicesPage(QWidget):
    """多设备同步页：应用内直接开启主电脑同步中心（复制配对码）或连接到主电脑（粘贴配对码即同步），无需命令行。"""

    _test_done = Signal(bool, str)

    def __init__(self, hub, pet):
        super().__init__()
        self.hub = hub
        self.pet = pet
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._sig = None
        self._loaded_cfg = False
        self._test_done.connect(self._on_test_done)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        # ---- 1. 主电脑接收端（同步中心） ----
        self.chk_hub = QCheckBox("开启")
        self.chk_hub.toggled.connect(self._on_toggle_hub)
        self.hub_box = CollapsibleBox("📡 主电脑接收（同步中心）", expanded=True, right_widget=self.chk_hub)
        self.head = make_label("", "sub", wrap=True)
        self.head.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.hub_box.body_lay.addWidget(self.head)
        hub_acts = QHBoxLayout()
        hub_acts.setSpacing(5)
        self.copy_pair_btn = QPushButton("📋 复制配对码")
        self.copy_pair_btn.setObjectName("primary")
        self.copy_pair_btn.setCursor(Qt.PointingHandCursor)
        self.copy_pair_btn.clicked.connect(self._copy_pairing_code)
        hub_acts.addWidget(self.copy_pair_btn)
        self.hub_info_btn = QPushButton("🔑 详情")
        self.hub_info_btn.setObjectName("smallBtn")
        self.hub_info_btn.setCursor(Qt.PointingHandCursor)
        self.hub_info_btn.clicked.connect(lambda: getattr(self.pet, "show_sync_info", lambda: None)())
        hub_acts.addWidget(self.hub_info_btn)
        self.hub_rot_btn = QPushButton("↻ 换密钥")
        self.hub_rot_btn.setObjectName("smallBtn")
        self.hub_rot_btn.setCursor(Qt.PointingHandCursor)
        self.hub_rot_btn.clicked.connect(self._rotate_secret)
        hub_acts.addWidget(self.hub_rot_btn)
        hub_acts.addStretch(1)
        self.hub_box.body_lay.addLayout(hub_acts)
        lay.addWidget(self.hub_box)

        # ---- 2. 连接到主电脑（内置上报客户端，无需找 agent.bat） ----
        self.client_box = CollapsibleBox("📤 连接到主电脑（上报本机）", expanded=True)
        cb = self.client_box.body_lay
        cb.addWidget(make_label("粘贴主电脑复制的「配对码」到地址栏会自动拆分填写", "tiny", wrap=True))

        r1 = QHBoxLayout()
        r1.setSpacing(5)
        r1.addWidget(make_label("地址", "sub"))
        self.agent_hub_edit = QLineEdit()
        self.agent_hub_edit.setMinimumWidth(0)
        self.agent_hub_edit.setPlaceholderText("192.168.1.48:47900 或粘贴配对码")
        self.agent_hub_edit.textChanged.connect(self._on_pairing_paste)
        r1.addWidget(self.agent_hub_edit, 1)
        cb.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(5)
        r2.addWidget(make_label("密钥", "sub"))
        self.agent_secret_edit = QLineEdit()
        self.agent_secret_edit.setMinimumWidth(0)
        self.agent_secret_edit.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        self.agent_secret_edit.setPlaceholderText("主电脑同步密钥")
        self.agent_secret_edit.textChanged.connect(self._on_pairing_paste)
        r2.addWidget(self.agent_secret_edit, 1)
        cb.addLayout(r2)

        r3 = QHBoxLayout()
        r3.setSpacing(5)
        r3.addWidget(make_label("本机", "sub"))
        self.agent_name_edit = QLineEdit()
        self.agent_name_edit.setMinimumWidth(0)
        self.agent_name_edit.setPlaceholderText("设备显示名称（可选）")
        r3.addWidget(self.agent_name_edit, 1)
        self.agent_titles_chk = QCheckBox("发标题")
        self.agent_titles_chk.setChecked(True)
        self.agent_titles_chk.setToolTip("同步会话标题（不同步对话内容和代码）")
        r3.addWidget(self.agent_titles_chk)
        cb.addLayout(r3)

        r4 = QHBoxLayout()
        r4.setSpacing(5)
        self.agent_save_btn = QPushButton("💾 保存并同步")
        self.agent_save_btn.setObjectName("primary")
        self.agent_save_btn.setCursor(Qt.PointingHandCursor)
        self.agent_save_btn.clicked.connect(self._on_save_agent)
        r4.addWidget(self.agent_save_btn)
        self.agent_test_btn = QPushButton("🔌 测试")
        self.agent_test_btn.setObjectName("smallBtn")
        self.agent_test_btn.setCursor(Qt.PointingHandCursor)
        self.agent_test_btn.clicked.connect(self._on_test_agent)
        r4.addWidget(self.agent_test_btn)
        self.agent_now_btn = QPushButton("↻")
        self.agent_now_btn.setObjectName("smallBtn")
        self.agent_now_btn.setToolTip("立即同步一次")
        self.agent_now_btn.setCursor(Qt.PointingHandCursor)
        self.agent_now_btn.clicked.connect(self._on_sync_now)
        r4.addWidget(self.agent_now_btn)
        self.agent_stop_btn = QPushButton("⏹")
        self.agent_stop_btn.setObjectName("smallBtn")
        self.agent_stop_btn.setToolTip("停止上报")
        self.agent_stop_btn.setCursor(Qt.PointingHandCursor)
        self.agent_stop_btn.clicked.connect(self._on_stop_agent)
        r4.addWidget(self.agent_stop_btn)
        r4.addStretch(1)
        cb.addLayout(r4)

        self.agent_status = make_label("未开启上报（如这台就是主电脑无需填写）", "tiny", wrap=True)
        cb.addWidget(self.agent_status)
        lay.addWidget(self.client_box)

        # ---- 3. 设备用量汇总 ----
        self.list_lay = QVBoxLayout()
        self.list_lay.setSpacing(8)
        lay.addLayout(self.list_lay)
        lay.addWidget(make_label("只同步 token 与金额数字，不同步对话内容和代码；同一条回复多台设备自动去重。",
                                 "tiny", wrap=True))
        lay.addStretch(1)

    def _on_toggle_hub(self, on):
        fn = getattr(self.pet, "set_sync_hub", None)
        if callable(fn):
            fn(bool(on), show_dialog=False)
        self._sig = None
        self.refresh()

    def _copy_pairing_code(self):
        from PySide6.QtWidgets import QApplication
        fn = getattr(self.pet, "sync_pairing_code", None)
        code = fn() if callable(fn) else ""
        if not code:
            sync = getattr(self.pet, "sync", None)
            code = getattr(sync, "secret", "") if sync is not None else ""
        if code:
            QApplication.clipboard().setText(code)
            say = getattr(self.pet, "say", None)
            if callable(say):
                say("已复制配对码，在另一台电脑粘贴到地址栏即可", 4500)

    def _rotate_secret(self):
        fn = getattr(self.pet, "rotate_sync_secret", None)
        if callable(fn):
            fn()
        self._sig = None
        self.refresh()

    def _on_pairing_paste(self, text):
        from . import agent as sync_agent_mod
        hub, sec = sync_agent_mod.parse_pairing_text(text)
        if hub and sec:
            self.agent_hub_edit.blockSignals(True)
            self.agent_secret_edit.blockSignals(True)
            self.agent_hub_edit.setText(hub)
            self.agent_secret_edit.setText(sec)
            self.agent_hub_edit.blockSignals(False)
            self.agent_secret_edit.blockSignals(False)
            self.agent_status.setText("✓ 已自动拆分地址与密钥，点「💾 保存并同步」即可连接")
            set_role(self.agent_status, "good")

    def _on_save_agent(self):
        hub = self.agent_hub_edit.text().strip()
        sec = self.agent_secret_edit.text().strip()
        name = self.agent_name_edit.text().strip()
        titles = bool(self.agent_titles_chk.isChecked())
        fn = getattr(self.pet, "configure_sync_agent", None)
        if not callable(fn):
            return
        ok, msg = fn(hub, sec, name=name, enabled=True, send_titles=titles)
        self.agent_status.setText(msg)
        set_role(self.agent_status, "good" if ok else "warn")
        self._sig = None
        self.refresh()

    def _on_test_agent(self):
        from . import agent as sync_agent_mod
        hub = self.agent_hub_edit.text().strip()
        sec = self.agent_secret_edit.text().strip()
        name = self.agent_name_edit.text().strip()
        self.agent_test_btn.setEnabled(False)
        self.agent_status.setText("正在测试连接主电脑…")
        set_role(self.agent_status, "sub")

        def job():
            ok, msg = sync_agent_mod.test_connection(hub, sec, name=name)
            self._test_done.emit(ok, msg)

        threading.Thread(target=job, daemon=True).start()

    def _on_test_done(self, ok, msg):
        self.agent_test_btn.setEnabled(True)
        self.agent_status.setText(("✅ " if ok else "⚠ ") + msg)
        set_role(self.agent_status, "good" if ok else "warn")

    def _on_sync_now(self):
        fn = getattr(self.pet, "sync_agent_now", None)
        if callable(fn):
            fn()
        self._sig = None
        self.refresh()

    def _on_stop_agent(self):
        fn = getattr(self.pet, "stop_sync_agent", None)
        if callable(fn):
            fn()
        self._sig = None
        self.refresh()

    def _load_agent_fields_once(self):
        if self._loaded_cfg:
            return
        self._loaded_cfg = True
        cfg_fn = getattr(self.pet, "sync_agent_config", None)
        cfg = cfg_fn() if callable(cfg_fn) else {}
        if isinstance(cfg, dict):
            self.agent_hub_edit.blockSignals(True)
            self.agent_secret_edit.blockSignals(True)
            self.agent_hub_edit.setText(str(cfg.get("hub") or ""))
            self.agent_secret_edit.setText(str(cfg.get("secret") or ""))
            self.agent_name_edit.setText(str(cfg.get("name") or ""))
            self.agent_titles_chk.setChecked(bool(cfg.get("send_titles", True)))
            self.agent_hub_edit.blockSignals(False)
            self.agent_secret_edit.blockSignals(False)

    def _row(self, name, sub, cells, online):
        box, b = make_box()
        top = QHBoxLayout()
        top.addWidget(make_label(name, "h"))
        top.addStretch(1)
        state = make_label("在线" if online else "离线", "good" if online else "sub")
        top.addWidget(state)
        b.addLayout(top)
        if sub:
            b.addWidget(make_label(sub, "tiny", wrap=True))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        for col, (title, value) in enumerate(cells):
            grid.addWidget(make_label(title, "tiny"), 0, col)
            grid.addWidget(make_label(value, "sub"), 1, col)
        b.addLayout(grid)
        return box

    @staticmethod
    def _cell(r):
        text = f"{fmt_tokens(r.get('tokens', 0))} · {fmt_money(r.get('cost', 0))}"
        if r.get("codex_tokens"):
            text += f"\nCodex {fmt_tokens(r['codex_tokens'])}"
        return text

    def refresh(self):
        pet = self.pet
        self._load_agent_fields_once()
        sync = getattr(pet, "sync", None)
        hub_running = bool(sync is not None and sync.running)
        if self.chk_hub.isChecked() != hub_running:
            self.chk_hub.blockSignals(True)
            self.chk_hub.setChecked(hub_running)
            self.chk_hub.blockSignals(False)
        self.copy_pair_btn.setEnabled(hub_running)
        self.hub_info_btn.setEnabled(hub_running)
        self.hub_rot_btn.setEnabled(hub_running)

        st_fn = getattr(pet, "sync_agent_status", None)
        ast = st_fn() if callable(st_fn) else {"running": False, "state": "idle", "message": "未开启", "last_ok": 0.0}
        self.agent_now_btn.setEnabled(bool(ast.get("running") or (self.agent_hub_edit.text().strip() and self.agent_secret_edit.text().strip())))
        self.agent_stop_btn.setEnabled(bool(ast.get("running")))

        store = getattr(pet, "sync_store", None)
        rows = store.device_rows() if store is not None else []
        local = self.hub.local or {}
        codex_local = getattr(getattr(pet, "codex", None), "local", None) or {}
        sig = (
            hub_running,
            getattr(sync, "error", "") if sync is not None else "",
            ast.get("state"), ast.get("message"), int(ast.get("last_ok") or 0),
            tuple((r["id"], r["last_seen"], r["online"]) for r in rows),
            local.get("at"), int(time.time() // 30),
        )
        if sig == self._sig:
            return
        self._sig = sig

        if hub_running:
            from . import sync_hub
            addrs = sync_hub.local_addresses()
            addr_text = " / ".join(f"{a}:{sync.port}" for a, _k in addrs[:2]) if addrs else f"端口 {sync.port}"
            self.head.setText(f"🟢 接收中 · {addr_text}\n点下方「复制配对码」粘贴到另一台电脑即可。")
            set_role(self.head, "good")
        elif sync is not None and sync.error:
            self.head.setText(sync.error)
            set_role(self.head, "warn")
        else:
            self.head.setText("未开启 · 如这台是主电脑，勾上右上角「开启」即可接收其他电脑汇总。")
            set_role(self.head, "sub")

        if ast.get("running"):
            st_kind = ast.get("state")
            msg = ast.get("message") or ""
            if st_kind == "ok":
                ago = fmt_ago(ast.get("last_ok")) if ast.get("last_ok") else ""
                self.agent_status.setText(f"🟢 {msg}" + (f" · {ago}" if ago else ""))
                set_role(self.agent_status, "good")
            elif st_kind == "error":
                self.agent_status.setText(f"🔴 {msg}")
                set_role(self.agent_status, "warn")
            else:
                self.agent_status.setText(f"⏳ {msg}")
                set_role(self.agent_status, "sub")

        clear_layout(self.list_lay)
        cells = []
        for n, title in ((1, "今天"), (7, "近 7 天"), (30, "近 30 天")):
            r = dict(local.get(f"r{n}") or {})
            cx = (codex_local.get(f"r{n}") or codex_local.get(f"d{n}") or {}) if isinstance(codex_local, dict) else {}
            if isinstance(cx, dict) and cx.get("tokens"):
                r["codex_tokens"] = cx.get("tokens")
            cells.append((title, self._cell(r)))
        self.list_lay.addWidget(self._row("这台电脑", "", cells, True))
        for r in rows:
            sub = f"最后一次同步：{fmt_ago(r['last_seen'])}"
            if r.get("platform"):
                sub += f" · {r['platform']}"
            cells = [(title, self._cell(r[f"r{n}"])) for n, title in ((1, "今天"), (7, "近 7 天"), (30, "近 30 天"))]
            self.list_lay.addWidget(self._row(r["name"], sub, cells, r["online"]))


class ProvidersPage(QWidget):
    """AI 平台总开关、密钥配置、自定义接口与网络代理。密钥仅存本机，不显示明文。"""

    _async_done = Signal(str, object)

    def __init__(self, pet, on_focus_lost=None):
        super().__init__()
        self.pet = pet
        self._on_focus_lost = on_focus_lost
        self._editing_custom = ""
        self._oauth_busy = False
        self._ds_verifying = False
        self._cp_verifying = False
        self._claude_connected = False
        self._custom_list_sig = None
        self._async_done.connect(self._on_async_done)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # ---- 单来源详情卡区（单来源聚焦模式下显示） ----
        self.list_wrap = QWidget()
        self.list_wrap.setAutoFillBackground(False)
        self.list_lay = QVBoxLayout(self.list_wrap)
        self.list_lay.setContentsMargins(0, 0, 0, 0)
        self.list_lay.setSpacing(8)
        lay.addWidget(self.list_wrap)

        # ---- 统一总栏：所有 AI 平台集中在此勾选启用 ----
        self.master_box, mb = make_box()
        self.master_box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        m_head = QHBoxLayout()
        m_head.setSpacing(6)
        m_head.addWidget(make_label("AI 平台总开关", "h"))
        m_head.addStretch(1)
        m_head.addWidget(make_label("统一勾选启用", "tiny"))
        mb.addLayout(m_head)

        from . import brand_icons
        # 1. Claude Code 行
        r_cl = QHBoxLayout()
        r_cl.setSpacing(6)
        cl_ico = QLabel()
        cl_ico.setFixedSize(16, 16)
        cl_ico.setPixmap(brand_icons.brand_pixmap("claude", 16))
        r_cl.addWidget(cl_ico)
        r_cl.addWidget(make_label("Claude Code", "h"))
        r_cl.addStretch(1)
        self.claude_status_lab = make_label("未连接", "tiny")
        r_cl.addWidget(self.claude_status_lab)
        self.claude_conn_btn = QPushButton("连接")
        self.claude_conn_btn.setObjectName("smallBtn")
        self.claude_conn_btn.setCursor(Qt.PointingHandCursor)
        self.claude_conn_btn.clicked.connect(self._toggle_claude_conn)
        r_cl.addWidget(self.claude_conn_btn)
        mb.addLayout(r_cl)

        # 2. Codex 行
        r_cx = QHBoxLayout()
        r_cx.setSpacing(6)
        self.codex_on = QCheckBox("Codex")
        self.codex_on.setIcon(brand_icons.brand_qicon("codex", 15))
        self.codex_on.setIconSize(QSize(15, 15))
        self.codex_on.toggled.connect(self._toggle_codex)
        r_cx.addWidget(self.codex_on)
        r_cx.addStretch(1)
        self.codex_status_lab = make_label("", "tiny")
        r_cx.addWidget(self.codex_status_lab)
        mb.addLayout(r_cx)

        # 3. Gemini 行（保留 self.ag_on 属性名兼容外部与测试）
        r_ag = QHBoxLayout()
        r_ag.setSpacing(6)
        self.ag_on = QCheckBox("Gemini")
        self.ag_on.setIcon(brand_icons.brand_qicon("gemini", 15))
        self.ag_on.setIconSize(QSize(15, 15))
        self.ag_on.toggled.connect(self._toggle_antigravity)
        r_ag.addWidget(self.ag_on)
        r_ag.addStretch(1)
        self.ag_status_lab = make_label("", "tiny")
        r_ag.addWidget(self.ag_status_lab)
        ag_cfg = QPushButton("配置")
        ag_cfg.setObjectName("smallBtn")
        ag_cfg.setCursor(Qt.PointingHandCursor)
        ag_cfg.clicked.connect(lambda: self.ag_box.set_expanded(True))
        r_ag.addWidget(ag_cfg)
        mb.addLayout(r_ag)

        # 4. DeepSeek 行（保留 self.ds_on 属性名兼容外部与测试）
        r_ds = QHBoxLayout()
        r_ds.setSpacing(6)
        self.ds_on = QCheckBox("DeepSeek")
        self.ds_on.setIcon(brand_icons.brand_qicon("deepseek", 15))
        self.ds_on.setIconSize(QSize(15, 15))
        self.ds_on.toggled.connect(self._toggle_deepseek)
        r_ds.addWidget(self.ds_on)
        r_ds.addStretch(1)
        self.ds_status_lab = make_label("", "tiny")
        r_ds.addWidget(self.ds_status_lab)
        ds_cfg = QPushButton("配密钥")
        ds_cfg.setObjectName("smallBtn")
        ds_cfg.setCursor(Qt.PointingHandCursor)
        ds_cfg.clicked.connect(self._focus_ds_input)
        r_ds.addWidget(ds_cfg)
        mb.addLayout(r_ds)

        # 5. GitHub Copilot 行（零配置自动读取本机登录，也支持粘贴 GitHub Token）
        r_cp = QHBoxLayout()
        r_cp.setSpacing(6)
        self.cp_on = QCheckBox("Copilot")
        self.cp_on.setIcon(brand_icons.brand_qicon("copilot", 15))
        self.cp_on.setIconSize(QSize(15, 15))
        self.cp_on.toggled.connect(self._toggle_copilot)
        r_cp.addWidget(self.cp_on)
        r_cp.addStretch(1)
        self.cp_status_lab = make_label("", "tiny")
        r_cp.addWidget(self.cp_status_lab)
        cp_cfg = QPushButton("配置")
        cp_cfg.setObjectName("smallBtn")
        cp_cfg.setCursor(Qt.PointingHandCursor)
        cp_cfg.clicked.connect(self._focus_cp_input)
        r_cp.addWidget(cp_cfg)
        mb.addLayout(r_cp)

        # 6. 已添加的自定义接口列表（动态渲染）
        self.custom_list_wrap = QWidget()
        self.custom_list_wrap.setAutoFillBackground(False)
        self.custom_list_lay = QVBoxLayout(self.custom_list_wrap)
        self.custom_list_lay.setContentsMargins(0, 4, 0, 0)
        self.custom_list_lay.setSpacing(4)
        self.custom_list_wrap.hide()
        mb.addWidget(self.custom_list_wrap)
        lay.addWidget(self.master_box)

        self._sig = None
        self._focus = ""
        self._wide = False

        # ---- DeepSeek 密钥与低额配置 ----
        self.ds_box = CollapsibleBox("DeepSeek 密钥与提醒", expanded=False, icon=brand_icons.brand_qicon("deepseek", 14))
        b = self.ds_box.body_lay
        row = QHBoxLayout()
        row.setSpacing(5)
        self.ds_key = QLineEdit()
        self.ds_key.setEchoMode(QLineEdit.Password)
        self.ds_key.setPlaceholderText("粘贴新 API Key（sk-…），回车直接保存")
        self.ds_key.returnPressed.connect(self._save_key)
        row.addWidget(self.ds_key, 1)
        self.ds_eye_btn = QPushButton("显示")
        self.ds_eye_btn.setObjectName("smallBtn")
        self.ds_eye_btn.setCheckable(True)
        self.ds_eye_btn.setCursor(Qt.PointingHandCursor)
        self.ds_eye_btn.setToolTip("显示 / 隐藏当前输入的密钥")
        self.ds_eye_btn.toggled.connect(self._toggle_ds_echo)
        row.addWidget(self.ds_eye_btn)
        b.addLayout(row)

        act = QHBoxLayout()
        act.setSpacing(6)
        self.ds_save_btn = QPushButton("保存并测试")
        self.ds_save_btn.setObjectName("primary")
        self.ds_save_btn.setCursor(Qt.PointingHandCursor)
        self.ds_save_btn.clicked.connect(self._save_key)
        act.addWidget(self.ds_save_btn)
        self.ds_del_btn = QPushButton("清除密钥")
        self.ds_del_btn.setObjectName("smallBtn")
        self.ds_del_btn.setCursor(Qt.PointingHandCursor)
        self.ds_del_btn.clicked.connect(self._drop_key)
        act.addWidget(self.ds_del_btn)
        act.addStretch(1)
        b.addLayout(act)

        self.ds_where = make_label("", "tiny", wrap=True)
        b.addWidget(self.ds_where)
        self.ds_msg = make_label("", "tiny", wrap=True)
        self.ds_msg.hide()
        b.addWidget(self.ds_msg)

        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(make_label("低额提醒", "sub"))
        self.ds_low = QDoubleSpinBox()
        self.ds_low.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.ds_low.setRange(0, 100000)
        self.ds_low.setDecimals(2)
        self.ds_low.setMinimumWidth(92)
        self.ds_low.setValue(self._float(pet.settings.value("deepseek_low", 10.0), 10.0))
        self.ds_low.valueChanged.connect(self._set_low)
        row.addWidget(self.ds_low)
        row.addWidget(make_label("元以下提醒（0=关闭）", "tiny"))
        row.addStretch(1)
        b.addLayout(row)
        lay.addWidget(self.ds_box)

        # ---- Gemini / Antigravity 配置 ----
        self.ag_box = CollapsibleBox("Gemini 来源配置", expanded=False, icon=brand_icons.brand_qicon("gemini", 14))
        b = self.ag_box.body_lay
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(make_label("读取方式", "sub"))
        self.ag_mode = QComboBox()
        self.ag_mode.setMinimumWidth(0)
        from .providers.antigravity import MODES as AG_MODES
        for k, v in AG_MODES.items():
            self.ag_mode.addItem(v, k)
        saved_mode = str(pet.settings.value("antigravity_mode", "auto") or "auto")
        idx = self.ag_mode.findData(saved_mode)
        if idx >= 0:
            self.ag_mode.setCurrentIndex(idx)
        self.ag_mode.currentIndexChanged.connect(self._set_ag_mode)
        row.addWidget(self.ag_mode, 1)
        b.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.ag_login_btn = QPushButton("登录 Google")
        self.ag_login_btn.setObjectName("soft")
        self.ag_login_btn.setCursor(Qt.PointingHandCursor)
        self.ag_login_btn.clicked.connect(self._start_ag_oauth)
        row.addWidget(self.ag_login_btn)
        self.ag_drop_btn = QPushButton("断开账号")
        self.ag_drop_btn.setObjectName("smallBtn")
        self.ag_drop_btn.setCursor(Qt.PointingHandCursor)
        self.ag_drop_btn.clicked.connect(self._drop_ag_oauth)
        row.addWidget(self.ag_drop_btn)
        row.addStretch(1)
        b.addLayout(row)
        self.ag_info = make_label("", "tiny", wrap=True)
        b.addWidget(self.ag_info)
        lay.addWidget(self.ag_box)

        # ---- GitHub Copilot 配置 ----
        self.cp_box = CollapsibleBox("GitHub Copilot 配置", expanded=False, icon=brand_icons.brand_qicon("copilot", 14))
        b = self.cp_box.body_lay
        self.cp_info = make_label("自动扫描本机 Copilot 登录（apps.json / hosts.json / gh CLI）", "tiny", wrap=True)
        b.addWidget(self.cp_info)
        cp_row = QHBoxLayout()
        cp_row.setSpacing(5)
        self.cp_key = QLineEdit()
        self.cp_key.setEchoMode(QLineEdit.Password)
        self.cp_key.setPlaceholderText("自动读取本机登录；也可粘贴 GitHub Token")
        self.cp_key.returnPressed.connect(self._save_copilot_token)
        cp_row.addWidget(self.cp_key, 1)
        self.cp_eye_btn = QPushButton("显示")
        self.cp_eye_btn.setObjectName("smallBtn")
        self.cp_eye_btn.setCheckable(True)
        self.cp_eye_btn.setCursor(Qt.PointingHandCursor)
        self.cp_eye_btn.toggled.connect(self._toggle_cp_echo)
        cp_row.addWidget(self.cp_eye_btn)
        b.addLayout(cp_row)

        cp_act = QHBoxLayout()
        cp_act.setSpacing(6)
        self.cp_save_btn = QPushButton("保存并测试")
        self.cp_save_btn.setObjectName("primary")
        self.cp_save_btn.setCursor(Qt.PointingHandCursor)
        self.cp_save_btn.clicked.connect(self._save_copilot_token)
        cp_act.addWidget(self.cp_save_btn)
        self.cp_del_btn = QPushButton("清除")
        self.cp_del_btn.setObjectName("smallBtn")
        self.cp_del_btn.setCursor(Qt.PointingHandCursor)
        self.cp_del_btn.clicked.connect(self._drop_copilot_token)
        cp_act.addWidget(self.cp_del_btn)
        cp_act.addStretch(1)
        b.addLayout(cp_act)

        self.cp_msg = make_label("", "tiny", wrap=True)
        self.cp_msg.hide()
        b.addWidget(self.cp_msg)
        lay.addWidget(self.cp_box)

        # ---- 添加自定义接口（极简 3 步 + 高级参数折叠） ----
        self.cu_preset = QComboBox()
        self.cu_preset.setMinimumWidth(0)
        from .providers.custom import METHODS, MODES, PRESETS
        for key, label, _ in PRESETS:
            self.cu_preset.addItem(label, key)
        self.cu_preset.currentIndexChanged.connect(self._apply_preset)
        self.cu_box = CollapsibleBox("▣ 添加自定义接口", expanded=False, right_widget=self.cu_preset)
        b = self.cu_box.body_lay

        # 常用预设快捷按钮（点一下自动填网址和解析路径，只需粘 Key）
        quick_row = QHBoxLayout()
        quick_row.setSpacing(4)
        for pkey, plab in (("openrouter", "OpenRouter"), ("siliconflow", "硅基流动"),
                           ("kimi", "Kimi"), ("newapi", "中转站")):
            pb = QPushButton(plab)
            pb.setObjectName("miniPill")
            pb.setCursor(Qt.PointingHandCursor)
            pb.clicked.connect(lambda _=False, k=pkey: self._select_preset_key(k))
            quick_row.addWidget(pb)
        quick_row.addStretch(1)
        b.addLayout(quick_row)

        # 核心必填 3 项：名称 / 网址 / API Key
        basic_grid = QGridLayout()
        basic_grid.setHorizontalSpacing(8)
        basic_grid.setVerticalSpacing(6)
        self.cu_name = QLineEdit()
        self.cu_name.setPlaceholderText("显示名称，如 OpenRouter")
        self.cu_url = QLineEdit()
        self.cu_url.setPlaceholderText("https://…")

        key_row = QHBoxLayout()
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.setSpacing(4)
        self.cu_key = QLineEdit()
        self.cu_key.setEchoMode(QLineEdit.Password)
        self.cu_key.setPlaceholderText("粘贴 API Key（自动填进请求头）")
        key_row.addWidget(self.cu_key, 1)
        self.cu_eye_btn = QPushButton("显示")
        self.cu_eye_btn.setObjectName("smallBtn")
        self.cu_eye_btn.setCheckable(True)
        self.cu_eye_btn.setCursor(Qt.PointingHandCursor)
        self.cu_eye_btn.toggled.connect(self._toggle_cu_echo)
        key_row.addWidget(self.cu_eye_btn)

        basic_grid.addWidget(make_label("名称", "sub"), 0, 0)
        basic_grid.addWidget(self.cu_name, 0, 1)
        basic_grid.addWidget(make_label("网址", "sub"), 1, 0)
        basic_grid.addWidget(self.cu_url, 1, 1)
        basic_grid.addWidget(make_label("密钥", "sub"), 2, 0)
        basic_grid.addLayout(key_row, 2, 1)
        basic_grid.setColumnStretch(1, 1)
        b.addLayout(basic_grid)

        # 技术参数默认折叠：普通用户选完预设直接粘密钥即可，无需看请求头和 JSON 路径
        self.cu_adv_box = CollapsibleBox("高级参数（路径 / 请求头 / 类型）", expanded=False)
        adv_grid = QGridLayout()
        adv_grid.setHorizontalSpacing(8)
        adv_grid.setVerticalSpacing(5)
        self.cu_path = QLineEdit()
        self.cu_path.setPlaceholderText("如 data.balance")
        self.cu_mode = QComboBox()
        self.cu_mode.setMinimumWidth(0)
        for k, v in MODES.items():
            self.cu_mode.addItem(v, k)
        self.cu_unit = QLineEdit()
        self.cu_unit.setPlaceholderText("USD / CNY / 次")
        self.cu_full = QDoubleSpinBox()
        self.cu_full.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.cu_full.setRange(0, 10000000)
        self.cu_full.setDecimals(2)
        self.cu_full.setToolTip("余额进度条满格值（0=仅判断是否大于0）")
        self.cu_method = QComboBox()
        self.cu_method.setMinimumWidth(0)
        for m in METHODS:
            self.cu_method.addItem(m, m)
        self.cu_method.currentIndexChanged.connect(self._sync_custom_method)
        self.cu_reset_path = QLineEdit()
        self.cu_reset_path.setPlaceholderText("可选，如 data.resets_at")
        self.cu_headers = QPlainTextEdit()
        self.cu_headers.setPlaceholderText("其它请求头，每行一个（如 X-Org: 123）")
        self.cu_headers.setFixedHeight(44)
        self.cu_body = QPlainTextEdit()
        self.cu_body.setPlaceholderText('{"key": "value"}')
        self.cu_body.setFixedHeight(40)
        self.cu_body_lab = make_label("请求体", "sub")

        adv_rows = (
            ("JSON 路径", self.cu_path),
            ("数值类型", self.cu_mode),
            ("单位", self.cu_unit),
            ("满格值", self.cu_full),
            ("请求方式", self.cu_method),
            ("重置路径", self.cu_reset_path),
            ("请求头", self.cu_headers),
            (self.cu_body_lab, self.cu_body),
        )
        for r, (title, w) in enumerate(adv_rows):
            lab = title if isinstance(title, QLabel) else make_label(title, "sub")
            adv_grid.addWidget(lab, r, 0)
            adv_grid.addWidget(w, r, 1)
        adv_grid.setColumnStretch(1, 1)
        self.cu_adv_box.body_lay.addLayout(adv_grid)
        b.addWidget(self.cu_adv_box)
        self._sync_custom_method()

        row = QHBoxLayout()
        row.setSpacing(6)
        self.cu_msg = make_label("", "tiny", wrap=True)
        row.addWidget(self.cu_msg, 1)
        self.cu_test_btn = QPushButton("测试连接")
        self.cu_test_btn.setObjectName("smallBtn")
        self.cu_test_btn.setCursor(Qt.PointingHandCursor)
        self.cu_test_btn.clicked.connect(self._test_custom)
        row.addWidget(self.cu_test_btn)
        self.cu_cancel_btn = QPushButton("取消")
        self.cu_cancel_btn.setObjectName("smallBtn")
        self.cu_cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cu_cancel_btn.hide()
        self.cu_cancel_btn.clicked.connect(self._cancel_edit_custom)
        row.addWidget(self.cu_cancel_btn)
        self.cu_save_btn = QPushButton("添加")
        self.cu_save_btn.setObjectName("primary")
        self.cu_save_btn.setCursor(Qt.PointingHandCursor)
        self.cu_save_btn.clicked.connect(self._add_custom)
        row.addWidget(self.cu_save_btn)
        b.addLayout(row)
        lay.addWidget(self.cu_box)

        # ---- 通用 Agent 自助接入（任意 Agent 一键/复制即可联动桌宠与统计） ----
        from .agent_stats import AGENT_TEMPLATES
        self.agent_box = CollapsibleBox("🔌 通用 Agent 自助接入", expanded=False)
        ab = self.agent_box.body_lay
        ab.addWidget(make_label("支持 Gemini CLI / Cursor / OpenCode / Windsurf / 任意脚本，自助接入即可联动状态与用量", "tiny", wrap=True))
        arow = QHBoxLayout()
        arow.setSpacing(6)
        arow.addWidget(make_label("接入方式", "sub"))
        self.agent_kind = QComboBox()
        self.agent_kind.setMinimumWidth(0)
        for ak, alabel in AGENT_TEMPLATES:
            self.agent_kind.addItem(alabel, ak)
        self.agent_kind.currentIndexChanged.connect(self._refresh_agent_box)
        arow.addWidget(self.agent_kind, 1)
        ab.addLayout(arow)

        self.agent_snippet = QPlainTextEdit()
        self.agent_snippet.setReadOnly(True)
        self.agent_snippet.setFixedHeight(96)
        ab.addWidget(self.agent_snippet)

        abtn = QHBoxLayout()
        abtn.setSpacing(6)
        self.agent_copy_btn = QPushButton("复制")
        self.agent_copy_btn.setObjectName("primary")
        self.agent_copy_btn.setCursor(Qt.PointingHandCursor)
        self.agent_copy_btn.clicked.connect(self._copy_agent_snippet)
        abtn.addWidget(self.agent_copy_btn)
        self.agent_gemini_btn = QPushButton("一键接入 Gemini")
        self.agent_gemini_btn.setObjectName("soft")
        self.agent_gemini_btn.setCursor(Qt.PointingHandCursor)
        self.agent_gemini_btn.clicked.connect(self._toggle_gemini_hooks)
        abtn.addWidget(self.agent_gemini_btn)
        self.agent_test_btn = QPushButton("测试联动")
        self.agent_test_btn.setObjectName("smallBtn")
        self.agent_test_btn.setCursor(Qt.PointingHandCursor)
        self.agent_test_btn.clicked.connect(self._test_agent_event)
        abtn.addWidget(self.agent_test_btn)
        abtn.addStretch(1)
        ab.addLayout(abtn)

        self.agent_msg = make_label("", "tiny", wrap=True)
        ab.addWidget(self.agent_msg)
        lay.addWidget(self.agent_box)
        self._refresh_agent_box()

        # ---- 网络代理 & 低额提醒 ----
        self.net_box = CollapsibleBox("🌐 网络代理与通用阈值", expanded=False)
        b = self.net_box.body_lay
        row = QHBoxLayout()
        row.setSpacing(5)
        self.proxy_edit = QLineEdit()
        self.proxy_edit.setPlaceholderText("http://127.0.0.1:7890（留空用系统网络）")
        self.proxy_edit.setText(str(pet.settings.value("proxy_url", "") or ""))
        self.proxy_edit.returnPressed.connect(self._save_proxy)
        row.addWidget(self.proxy_edit, 1)
        btn = QPushButton("保存")
        btn.setObjectName("smallBtn")
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(self._save_proxy)
        row.addWidget(btn)
        btn = QPushButton("清除")
        btn.setObjectName("smallBtn")
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(self._clear_proxy)
        row.addWidget(btn)
        b.addLayout(row)
        self.proxy_msg = make_label("", "tiny", wrap=True)
        b.addWidget(self.proxy_msg)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(make_label("低额提醒", "sub"))
        self.low_pct_spin = QDoubleSpinBox()
        self.low_pct_spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.low_pct_spin.setRange(0, 95)
        self.low_pct_spin.setDecimals(0)
        self.low_pct_spin.setSuffix("%")
        self.low_pct_spin.setMinimumWidth(72)
        self.low_pct_spin.setValue(self._float(pet.settings.value("quota_alert_low_pct", 20.0), 20.0))
        self.low_pct_spin.valueChanged.connect(self._save_alert_prefs)
        row.addWidget(self.low_pct_spin)
        self.refill_cb = QCheckBox("回满提醒")
        raw_refill = pet.settings.value("quota_refill_alerts", True)
        self.refill_cb.setChecked(raw_refill.lower() in ("1", "true", "yes") if isinstance(raw_refill, str) else bool(raw_refill))
        self.refill_cb.toggled.connect(self._save_alert_prefs)
        row.addWidget(self.refill_cb)
        row.addStretch(1)
        b.addLayout(row)

        brow = QHBoxLayout()
        brow.setSpacing(6)
        brow.addWidget(make_label("每日花费提醒", "sub"))
        self.budget_spin = QDoubleSpinBox()
        self.budget_spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.budget_spin.setRange(0, 10000)
        self.budget_spin.setDecimals(1)
        self.budget_spin.setPrefix("$")
        self.budget_spin.setMinimumWidth(82)
        self.budget_spin.setValue(self._float(pet.settings.value("daily_budget_usd", 0.0), 0.0))
        self.budget_spin.valueChanged.connect(self._save_daily_budget)
        brow.addWidget(self.budget_spin)
        brow.addWidget(make_label("美元/天（0=关闭）", "tiny"))
        brow.addStretch(1)
        b.addLayout(brow)
        lay.addWidget(self.net_box)
        lay.addStretch(1)

    @staticmethod
    def _float(v, default):
        try:
            return float(v)
        except (TypeError, ValueError):
            return default

    # ---------------- 总开关与密钥动作 ----------------

    def _confs(self):
        return self.pet.provider_configs()

    def _focus_ds_input(self):
        self.ds_box.set_expanded(True)
        win = self.window()
        if win is not None:
            win.activateWindow()
        self.ds_key.setFocus()

    def _toggle_ds_echo(self, show):
        self.ds_key.setEchoMode(QLineEdit.Normal if show else QLineEdit.Password)
        self.ds_eye_btn.setText("隐藏" if show else "显示")

    def _toggle_cu_echo(self, show):
        self.cu_key.setEchoMode(QLineEdit.Normal if show else QLineEdit.Password)
        self.cu_eye_btn.setText("隐藏" if show else "显示")

    def _toggle_claude_conn(self):
        fn = getattr(self.pet, "disconnect_claude_hooks" if self._claude_connected else "connect_claude_hooks", None)
        if callable(fn):
            fn()
        self._sig = None
        self.refresh()

    def _toggle_codex(self, on):
        fn = getattr(self.pet, "_toggle", None)
        if callable(fn):
            fn("codex_on", "codex", bool(on))
        else:
            setattr(self.pet, "codex_on", bool(on))
        self._sig = None
        self.refresh()

    def _toggle_antigravity(self, on):
        conf = [c for c in self._confs() if c["kind"] != "antigravity"]
        if on:
            mode = str(self.ag_mode.currentData() or "auto")
            conf.append({"id": "antigravity", "kind": "antigravity", "name": "Gemini (AG)", "mode": mode})
        if [c["id"] for c in conf] != [c["id"] for c in self._confs()]:
            was_focused = (self._focus == "antigravity" and not on)
            self.pet.save_provider_configs(conf)
            self._sig = None
            if was_focused and callable(self._on_focus_lost):
                self._on_focus_lost()
                return
            self.refresh()

    def _set_ag_mode(self):
        mode = str(self.ag_mode.currentData() or "auto")
        self.pet.settings.setValue("antigravity_mode", mode)
        conf = self._confs()
        changed = False
        for c in conf:
            if c.get("kind") == "antigravity":
                c["mode"] = mode
                changed = True
        if changed:
            self.pet.save_provider_configs(conf)
        p = self.pet.providers.get("antigravity")
        if p is not None and hasattr(p, "set_mode"):
            p.set_mode(mode)
        self._sig = None
        self.refresh()

    def _start_ag_oauth(self):
        if self._oauth_busy:
            return
        self._oauth_busy = True
        self.ag_login_btn.setEnabled(False)
        self.ag_info.setText("正在打开浏览器授权 Google 账号……")

        def worker():
            from . import antigravity as ag
            try:
                cred = ag.start_oauth_login()
                self._async_done.emit("ag_oauth", {"ok": True, "cred": cred})
            except Exception as err:
                self._async_done.emit("ag_oauth", {"ok": False, "error": str(err)})

        threading.Thread(target=worker, daemon=True, name="ag-oauth-login").start()

    def _drop_ag_oauth(self):
        from .providers.antigravity import SECRET_NAME
        self.pet.secrets.remove(SECRET_NAME)
        p = self.pet.providers.get("antigravity")
        if p is not None:
            p.account_email = ""
            p.refresh(force=True)
        self._sig = None
        self.refresh()

    def _save_proxy(self):
        url = self.pet.set_proxy_url(self.proxy_edit.text())
        self.proxy_edit.setText(url)
        self.proxy_msg.setText(f"已启用：{url}" if url else "已切回系统默认网络")

    def _clear_proxy(self):
        self.proxy_edit.clear()
        self._save_proxy()

    def _save_alert_prefs(self):
        self.pet.set_alert_prefs(self.low_pct_spin.value(), self.refill_cb.isChecked())

    def _toggle_deepseek(self, on):
        conf = [c for c in self._confs() if c["kind"] != "deepseek"]
        if on:
            conf.append({"id": "deepseek", "kind": "deepseek"})
        if [c["id"] for c in conf] != [c["id"] for c in self._confs()]:
            was_focused = (self._focus == "deepseek" and not on)
            self.pet.save_provider_configs(conf)
            self._sig = None
            if was_focused and callable(self._on_focus_lost):
                self._on_focus_lost()
                return
            self.refresh()

    def _set_ds_msg(self, text, role="tiny"):
        if not text:
            self.ds_msg.hide()
            self.ds_msg.setText("")
            return
        set_role(self.ds_msg, role)
        self.ds_msg.setText(text)
        self.ds_msg.show()

    def _save_key(self):
        from .providers import clean_api_key, mask_api_key
        from .providers.deepseek import SECRET_NAME
        key = clean_api_key(self.ds_key.text())
        if not key:
            self._set_ds_msg("请先粘贴 DeepSeek API Key（sk- 开头）", "warn")
            self.ds_key.setFocus()
            return
        self.pet.secrets.set(SECRET_NAME, key)
        self.ds_key.clear()
        self.ds_eye_btn.setChecked(False)
        self._ds_verifying = True
        self._set_ds_msg(f"已保存 {mask_api_key(key)}，正在立即验证…", "sub")
        if not self.ds_on.isChecked():
            self.ds_on.setChecked(True)
        p = self.pet.providers.get("deepseek")
        if p is not None:
            p.refresh(force=True)
        self._sig = None
        self.refresh()

    def _drop_key(self):
        from .providers.deepseek import SECRET_NAME
        self.pet.secrets.remove(SECRET_NAME)
        self.ds_key.clear()
        self._ds_verifying = False
        self._set_ds_msg("已清除密钥，可粘贴新的 API Key", "sub")
        p = self.pet.providers.get("deepseek")
        if p is not None:
            p.refresh(force=True)
        self._sig = None
        self.refresh()

    def _set_low(self, value):
        self.pet.settings.setValue("deepseek_low", float(value))
        p = self.pet.providers.get("deepseek")
        if p is not None:
            p.set_low(value)

    def _focus_cp_input(self):
        self.cp_box.set_expanded(True)
        win = self.window()
        if win is not None:
            win.activateWindow()
        self.cp_key.setFocus()

    def _toggle_cp_echo(self, show):
        self.cp_key.setEchoMode(QLineEdit.Normal if show else QLineEdit.Password)
        self.cp_eye_btn.setText("隐藏" if show else "显示")

    def _toggle_copilot(self, on):
        conf = [c for c in self._confs() if c["kind"] != "copilot"]
        if on:
            conf.append({"id": "copilot", "kind": "copilot", "name": "Copilot"})
        if [c["id"] for c in conf] != [c["id"] for c in self._confs()]:
            was_focused = (self._focus == "copilot" and not on)
            self.pet.save_provider_configs(conf)
            self._sig = None
            if was_focused and callable(self._on_focus_lost):
                self._on_focus_lost()
                return
            self.refresh()

    def _set_cp_msg(self, text, role="tiny"):
        if not text:
            self.cp_msg.hide()
            self.cp_msg.setText("")
            return
        set_role(self.cp_msg, role)
        self.cp_msg.setText(text)
        self.cp_msg.show()

    def _save_copilot_token(self):
        from .providers import clean_api_key, mask_api_key
        from .providers.copilot import SECRET_NAME
        tok = clean_api_key(self.cp_key.text())
        if tok:
            self.pet.secrets.set(SECRET_NAME, tok)
            self.cp_key.clear()
            self.cp_eye_btn.setChecked(False)
            self._set_cp_msg(f"已保存 {mask_api_key(tok)}，正在验证…", "sub")
        else:
            self._set_cp_msg("将自动尝试读取本机 Copilot 登录并测试…", "sub")
        self._cp_verifying = True
        if not self.cp_on.isChecked():
            self.cp_on.setChecked(True)
        p = self.pet.providers.get("copilot")
        if p is not None:
            p.refresh(force=True)
        self._sig = None
        self.refresh()

    def _drop_copilot_token(self):
        from .providers.copilot import SECRET_NAME
        self.pet.secrets.remove(SECRET_NAME)
        self.cp_key.clear()
        self._cp_verifying = False
        self._set_cp_msg("已清除手动 Token，将回退到本机自动读取", "sub")
        p = self.pet.providers.get("copilot")
        if p is not None:
            p.refresh(force=True)
        self._sig = None
        self.refresh()

    def _sync_custom_method(self):
        is_post = str(self.cu_method.currentData() or "GET").upper() == "POST"
        self.cu_body_lab.setVisible(is_post)
        self.cu_body.setVisible(is_post)

    def _select_preset_key(self, key):
        idx = self.cu_preset.findData(key)
        if idx >= 0:
            if self.cu_preset.currentIndex() == idx:
                self._apply_preset()
            else:
                self.cu_preset.setCurrentIndex(idx)

    def _effective_custom_headers(self):
        from .providers.custom import apply_bearer_key, parse_headers
        hdrs = parse_headers(self.cu_headers.toPlainText())
        raw_key = self.cu_key.text().strip()
        if raw_key:
            hdrs = apply_bearer_key(hdrs, raw_key)
        return hdrs

    def _apply_preset(self):
        from .providers.custom import PRESETS
        key = self.cu_preset.currentData()
        preset = next((d for k, _, d in PRESETS if k == key), None)
        if not preset:
            if key == "custom":
                self.cu_adv_box.set_expanded(True)
            return
        self.cu_box.set_expanded(True)
        self.cu_name.setText(preset.get("name", ""))
        midx = self.cu_method.findData(preset.get("method", "GET"))
        if midx >= 0:
            self.cu_method.setCurrentIndex(midx)
        self.cu_url.setText(preset.get("url", ""))
        self.cu_key.clear()
        self.cu_headers.setPlainText(preset.get("headers", ""))
        self.cu_body.setPlainText(preset.get("body", ""))
        self.cu_path.setText(preset.get("path", ""))
        self.cu_reset_path.setText(preset.get("reset_path", ""))
        self.cu_unit.setText(preset.get("unit", ""))
        self.cu_full.setValue(float(preset.get("full") or 0))
        mode_idx = self.cu_mode.findData(preset.get("mode", "balance"))
        if mode_idx >= 0:
            self.cu_mode.setCurrentIndex(mode_idx)
        # 选预设后默认折叠技术参数，只让用户填密钥（中转站再顺手改一下域名）
        self.cu_adv_box.set_expanded(False)
        set_role(self.cu_msg, "sub")
        self.cu_msg.setText("已填入模板：粘贴 API Key 后点「测试连接」或「添加」")
        self.cu_key.setFocus()
        _sync_parent_scroll(self)

    def _test_custom(self):
        from .providers.custom import fetch_custom_window
        url = self.cu_url.text().strip()
        path = self.cu_path.text().strip()
        if not url or not path:
            set_role(self.cu_msg, "warn")
            self.cu_msg.setText("请先填网址和 JSON 路径（或在右上角选预设）")
            if not path:
                self.cu_adv_box.set_expanded(True)
            return
        headers = self._effective_custom_headers()
        method = str(self.cu_method.currentData() or "GET")
        body = self.cu_body.toPlainText()
        mode = str(self.cu_mode.currentData() or "balance")
        unit = self.cu_unit.text().strip()
        reset_path = self.cu_reset_path.text().strip()
        full = self.cu_full.value()
        self.cu_test_btn.setEnabled(False)
        set_role(self.cu_msg, "sub")
        self.cu_msg.setText("正在测试连接…")

        def worker():
            try:
                win = fetch_custom_window(url, headers, path, mode=mode, unit=unit,
                                          reset_path=reset_path, full=full, method=method, body=body)
                self._async_done.emit("custom_test", {"ok": True, "win": win})
            except Exception as err:
                self._async_done.emit("custom_test", {"ok": False, "error": str(err)})

        threading.Thread(target=worker, daemon=True, name="custom-test").start()

    def _on_async_done(self, kind, payload):
        if kind == "ag_oauth":
            self._oauth_busy = False
            self.ag_login_btn.setEnabled(True)
            if payload.get("ok"):
                from .providers.antigravity import SECRET_NAME
                cred = payload["cred"]
                self.pet.secrets.set_json(SECRET_NAME, cred)
                if not self.ag_on.isChecked():
                    self.ag_on.setChecked(True)
                p = self.pet.providers.get("antigravity")
                if p is not None:
                    p.refresh(force=True)
                email = cred.get("email") or "已连接"
                self.ag_info.setText(f"已登录（{email}），正在刷新…")
                self._sig = None
                self.refresh()
            else:
                self.ag_info.setText("登录失败：" + str(payload.get("error") or "未知错误"))
        elif kind == "custom_test":
            self.cu_test_btn.setEnabled(True)
            if payload.get("ok"):
                from .providers import win_value_text
                win = payload["win"]
                extra = " · 已识别重置时间" if win.get("resets_at") else ""
                set_role(self.cu_msg, "good")
                self.cu_msg.setText(f"✓ 连接成功：{win.get('label', '')} {win_value_text(win)}{extra}")
            else:
                set_role(self.cu_msg, "warn")
                self.cu_msg.setText("✗ 连接失败：" + str(payload.get("error") or "未知错误"))

    def _edit_custom(self, pid):
        from .providers.custom import extract_bearer_key, format_headers
        conf = next((c for c in self._confs() if c.get("id") == pid and c.get("kind") == "custom"), None)
        if conf is None:
            return
        sec = self.pet.secrets.get_json("custom_" + pid, {}) or {}
        self._editing_custom = pid
        self.cu_box.set_title(f"▣ 编辑接口：{conf.get('name') or pid}")
        self.cu_box.set_expanded(True)
        self.cu_save_btn.setText("保存")
        self.cu_cancel_btn.show()
        self.cu_name.setText(conf.get("name") or "")
        midx = self.cu_method.findData(str(conf.get("method") or "GET").upper())
        if midx >= 0:
            self.cu_method.setCurrentIndex(midx)
        self.cu_url.setText(sec.get("url") or "")
        hdrs = sec.get("headers") or {}
        self.cu_key.setText(extract_bearer_key(hdrs))
        self.cu_headers.setPlainText(format_headers(hdrs))
        self.cu_body.setPlainText(sec.get("body") or "")
        self.cu_path.setText(conf.get("path") or "")
        self.cu_reset_path.setText(conf.get("reset_path") or "")
        self.cu_unit.setText(conf.get("unit") or "")
        self.cu_full.setValue(float(conf.get("full") or 0))
        mode_idx = self.cu_mode.findData(conf.get("mode") or "balance")
        if mode_idx >= 0:
            self.cu_mode.setCurrentIndex(mode_idx)
        set_role(self.cu_msg, "sub")
        self.cu_msg.setText("修改后点「保存」生效")
        _sync_parent_scroll(self)

    def _cancel_edit_custom(self):
        self._editing_custom = ""
        self.cu_box.set_title("▣ 添加自定义接口")
        self.cu_save_btn.setText("添加")
        self.cu_cancel_btn.hide()
        for w in (self.cu_name, self.cu_url, self.cu_key, self.cu_path, self.cu_reset_path, self.cu_unit):
            w.clear()
        self.cu_eye_btn.setChecked(False)
        self.cu_headers.clear()
        self.cu_body.clear()
        self.cu_full.setValue(0)
        self.cu_method.setCurrentIndex(0)
        self.cu_msg.setText("")

    def _add_custom(self):
        name = self.cu_name.text().strip()
        url = self.cu_url.text().strip()
        path = self.cu_path.text().strip()
        if not name or not path or not url.lower().startswith(("https://", "http://")):
            set_role(self.cu_msg, "warn")
            self.cu_msg.setText("名称、有效网址和 JSON 路径必填")
            if not path:
                self.cu_adv_box.set_expanded(True)
            return
        method = str(self.cu_method.currentData() or "GET").upper()
        item = {
            "kind": "custom",
            "name": name,
            "method": method,
            "path": path,
            "reset_path": self.cu_reset_path.text().strip(),
            "unit": self.cu_unit.text().strip(),
            "full": float(self.cu_full.value()),
            "mode": self.cu_mode.currentData(),
        }
        confs = self._confs()
        if self._editing_custom:
            pid = self._editing_custom
            item["id"] = pid
            confs = [item if c["id"] == pid else c for c in confs]
            msg = f"✓ 已更新「{name}」"
        else:
            ids = {c["id"] for c in confs}
            n = 1
            while f"custom{n}" in ids:
                n += 1
            pid = f"custom{n}"
            item["id"] = pid
            confs = confs + [item]
            msg = f"✓ 已添加「{name}」"
        self.pet.secrets.set_json("custom_" + pid, {
            "url": url,
            "headers": self._effective_custom_headers(),
            "body": self.cu_body.toPlainText() if method == "POST" else "",
        })
        self.pet.save_provider_configs(confs)
        self._cancel_edit_custom()
        set_role(self.cu_msg, "good")
        self.cu_msg.setText(msg)
        self._sig = None
        self.refresh()

    def _remove(self, pid):
        was_focused = (self._focus == pid)
        if self._editing_custom == pid:
            self._cancel_edit_custom()
        conf = [c for c in self._confs() if c["id"] != pid]
        if pid.startswith("custom"):
            self.pet.secrets.remove("custom_" + pid)
        self.pet.save_provider_configs(conf)
        self._sig = None
        if was_focused and callable(self._on_focus_lost):
            self._on_focus_lost()
            return
        self.refresh()

    # ---------------- 显示 ----------------

    def focus(self, pid):
        self._focus = pid or ""
        self._sig = None

    def set_wide(self, wide):
        w = bool(wide)
        if w != self._wide:
            self._wide = w
            self._sig = None
            if self.isVisible():
                self.refresh()

    def _box(self, st):
        from . import brand_icons
        from .providers import win_value_text
        box, b = make_box()
        head = QHBoxLayout()
        head.setSpacing(6)
        title = st["name"].replace(" (AG)", "")
        ico = QLabel()
        ico.setFixedSize(16, 16)
        ico.setPixmap(brand_icons.brand_pixmap(st.get("kind") or st["id"], 16, name=title))
        head.addWidget(ico)
        head.addWidget(make_label(title, "h"))
        head.addStretch(1)
        if st["kind"] not in ("claude", "codex"):
            btn = QPushButton("刷新")
            btn.setObjectName("smallBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=st["id"]: (
                self.pet.providers[i].refresh(force=True) if i in self.pet.providers else None
            ))
            head.addWidget(btn)
        if st["kind"] in ("antigravity", "deepseek", "copilot"):
            off_btn = QPushButton("停用")
            off_btn.setObjectName("smallBtn")
            off_btn.setCursor(Qt.PointingHandCursor)
            off_btn.setToolTip("停用此平台（可在「＋ 平台」总开关里随时重新勾选）")
            if st["kind"] == "antigravity":
                off_btn.clicked.connect(lambda: self.ag_on.setChecked(False))
            elif st["kind"] == "copilot":
                off_btn.clicked.connect(lambda: self.cp_on.setChecked(False))
            else:
                off_btn.clicked.connect(lambda: self.ds_on.setChecked(False))
            head.addWidget(off_btn)
        elif st["kind"] == "custom":
            edit_btn = QPushButton("编辑")
            edit_btn.setObjectName("smallBtn")
            edit_btn.setCursor(Qt.PointingHandCursor)
            edit_btn.clicked.connect(lambda _=False, i=st["id"]: self._edit_custom(i))
            head.addWidget(edit_btn)
            btn = QPushButton("删除")
            btn.setObjectName("smallBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=st["id"]: self._remove(i))
            head.addWidget(btn)
        b.addLayout(head)
        if not st["windows"]:
            b.addWidget(make_label(st["error"] or "等待数据…", "warn" if st["error_kind"] in ("key", "login", "expired", "verify") else "sub"))
            if st["error_text"] and st["error_text"] != st["error"]:
                b.addWidget(make_label(st["error_text"], "tiny", wrap=True))
        now = time.time()
        wins = st["windows"] or []

        def _build_win_card(w):
            cell = QFrame()
            cell.setObjectName("row")
            cl = QVBoxLayout(cell)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(5)
            row = QHBoxLayout()
            row.addWidget(make_label(w.get("label") or "", "sub"))
            row.addStretch(1)
            val_lab = make_label(win_value_text(w), "h")
            rgb_txt = {"good": GOOD, "warn": WARN, "bad": BAD}.get(w.get("level"))
            if rgb_txt is not None:
                val_lab.setStyleSheet("color: rgb(%d, %d, %d); font-weight: 700;" % rgb_txt)
            row.addWidget(val_lab)
            cl.addLayout(row)
            bar = Bar(7)
            rgb = {"good": GOOD, "warn": WARN, "bad": BAD}.get(w.get("level"), (220, 205, 212))
            bar.set(w.get("frac") or 0.0, rgb)
            cl.addWidget(bar)
            extra = []
            if w.get("resets_at") and w["resets_at"] > now:
                extra.append(f"⏱ {fmt_clock(w['resets_at'])} · {fmt_span(w['resets_at'] - now)}")
            if w.get("detail"):
                extra.append(w["detail"])
            if extra:
                cl.addWidget(make_label(" · ".join(extra), "tiny", wrap=True))
            cl.addStretch(1)
            return cell

        if self._wide and len(wins) >= 2:
            # 宽窗多窗口（如 Gemini 多模型 / Copilot 双配额）采用双列卡片网格，进度条比例自然利落
            grid = QGridLayout()
            grid.setContentsMargins(0, 2, 0, 2)
            grid.setHorizontalSpacing(10)
            grid.setVerticalSpacing(8)
            for idx, w in enumerate(wins):
                grid.addWidget(_build_win_card(w), idx // 2, idx % 2)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            b.addLayout(grid)
        elif self._wide and len(wins) == 1:
            # 宽窗单窗口（如 DeepSeek 余额）：左大数字 + 右适中进度条，避免整行拉成 850px 超长细条
            w = wins[0]
            hrow = QHBoxLayout()
            hrow.setSpacing(14)
            left_col = QVBoxLayout()
            left_col.setSpacing(2)
            left_col.addWidget(make_label(w.get("label") or "", "sub"))
            big_val = make_label(win_value_text(w), "big")
            rgb_txt = {"good": GOOD, "warn": WARN, "bad": BAD}.get(w.get("level"))
            if rgb_txt is not None:
                big_val.setStyleSheet("color: rgb(%d, %d, %d);" % rgb_txt)
            left_col.addWidget(big_val)
            hrow.addLayout(left_col)

            right_col = QVBoxLayout()
            right_col.setSpacing(4)
            right_col.addStretch(1)
            if w.get("frac") is not None:
                bar = Bar(8)
                bar.setMaximumWidth(360)
                rgb = {"good": GOOD, "warn": WARN, "bad": BAD}.get(w.get("level"), (220, 205, 212))
                bar.set(w.get("frac") or 0.0, rgb)
                right_col.addWidget(bar)
            extra = []
            if w.get("resets_at") and w["resets_at"] > now:
                extra.append(f"⏱ {fmt_clock(w['resets_at'])} · {fmt_span(w['resets_at'] - now)}")
            if w.get("detail"):
                extra.append(w["detail"])
            if extra:
                right_col.addWidget(make_label(" · ".join(extra), "tiny", wrap=True))
            right_col.addStretch(1)
            hrow.addLayout(right_col, 1)
            b.addLayout(hrow)
        else:
            for w in wins:
                row = QHBoxLayout()
                row.addWidget(make_label(w.get("label") or "", "sub"))
                row.addStretch(1)
                row.addWidget(make_label(win_value_text(w), "h"))
                b.addLayout(row)
                bar = Bar(6)
                rgb = {"good": GOOD, "warn": WARN, "bad": BAD}.get(w.get("level"), (220, 205, 212))
                bar.set(w.get("frac") or 0.0, rgb)
                b.addWidget(bar)
                extra = []
                if w.get("resets_at") and w["resets_at"] > now:
                    extra.append(f"⏱ {fmt_clock(w['resets_at'])} · {fmt_span(w['resets_at'] - now)}")
                if w.get("detail"):
                    extra.append(w["detail"])
                if extra:
                    b.addWidget(make_label(" · ".join(extra), "tiny", wrap=True))
        if st["windows"] and st.get("age") is not None:
            b.addWidget(make_label(f"{fmt_span(st['age'])}前" if st["age"] >= 60 else "刚刚更新", "tiny"))
        return box

    def _agent_port(self):
        return int(getattr(self.pet, "port", 0) or getattr(getattr(self.pet, "server", None), "port", 47828) or 47828)

    def _refresh_agent_box(self):
        from .agent_stats import build_agent_snippet, cursor_hooks_status, gemini_hooks_status
        kind = str(self.agent_kind.currentData() or "gemini_cli")
        self.agent_snippet.setPlainText(build_agent_snippet(kind, port=self._agent_port()))
        if kind == "gemini_cli":
            self.agent_gemini_btn.setVisible(True)
            st = gemini_hooks_status()
            self._gemini_hooks_installed = bool(st.get("installed"))
            self.agent_gemini_btn.setText("断开 Gemini" if self._gemini_hooks_installed else "一键接入 Gemini")
            if self._gemini_hooks_installed:
                set_role(self.agent_msg, "good")
                self.agent_msg.setText(f"✓ Gemini CLI 钩子已写入 {st.get('path')}")
            else:
                set_role(self.agent_msg, "tiny")
                self.agent_msg.setText("点击「一键接入」自动写入 ~/.gemini/settings.json，无需手动改文件")
        elif kind == "cursor":
            self.agent_gemini_btn.setVisible(True)
            st = cursor_hooks_status()
            self._cursor_hooks_installed = bool(st.get("installed"))
            self.agent_gemini_btn.setText("断开 Cursor" if self._cursor_hooks_installed else "一键接入 Cursor")
            if self._cursor_hooks_installed:
                set_role(self.agent_msg, "good")
                self.agent_msg.setText(f"✓ Cursor 钩子已写入 {st.get('path')}")
            else:
                set_role(self.agent_msg, "tiny")
                self.agent_msg.setText("点击「一键接入」自动写入 ~/.cursor/hooks.json，保存后重启 Cursor 即可联动")
        else:
            self.agent_gemini_btn.setVisible(False)
            set_role(self.agent_msg, "tiny")
            self.agent_msg.setText(f"本地接收地址：http://127.0.0.1:{self._agent_port()}/agent/event（仅限本机）")

    def _copy_agent_snippet(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.agent_snippet.toPlainText())
        set_role(self.agent_msg, "good")
        self.agent_msg.setText("✓ 已复制配置到剪贴板")

    def _toggle_gemini_hooks(self):
        kind = str(self.agent_kind.currentData() or "gemini_cli")
        if kind == "cursor":
            if getattr(self, "_cursor_hooks_installed", False):
                fn = getattr(self.pet, "uninstall_cursor_hooks", None)
                ok, path = fn() if callable(fn) else (False, "")
                set_role(self.agent_msg, "sub" if ok else "warn")
                self.agent_msg.setText("已移除 Cursor 钩子" if ok else "移除失败")
            else:
                fn = getattr(self.pet, "install_cursor_hooks", None)
                ok, path = fn() if callable(fn) else (False, "")
                set_role(self.agent_msg, "good" if ok else "warn")
                self.agent_msg.setText(f"✓ 已自动写入 {path}" if ok else "写入失败")
            self._refresh_agent_box()
            return
        if getattr(self, "_gemini_hooks_installed", False):
            fn = getattr(self.pet, "uninstall_gemini_cli_hooks", None)
            ok, path = fn() if callable(fn) else (False, "")
            set_role(self.agent_msg, "sub" if ok else "warn")
            self.agent_msg.setText("已移除 Gemini CLI 钩子" if ok else "移除失败")
        else:
            fn = getattr(self.pet, "install_gemini_cli_hooks", None)
            ok, path = fn() if callable(fn) else (False, "")
            set_role(self.agent_msg, "good" if ok else "warn")
            self.agent_msg.setText(f"✓ 已自动写入 {path}" if ok else "写入失败")
        self._refresh_agent_box()

    def _test_agent_event(self):
        kind = str(self.agent_kind.currentData() or "gemini_cli")
        fn = getattr(self.pet, "send_test_agent_event", None)
        if callable(fn):
            fn(kind)
            set_role(self.agent_msg, "good")
            self.agent_msg.setText("✓ 已发送测试事件，看看桌宠 Hanaki 的反应吧~")

    def _save_daily_budget(self, val):
        fn = getattr(self.pet, "set_daily_budget", None)
        if callable(fn):
            fn(float(val))
        else:
            self.pet.settings.setValue("daily_budget_usd", float(val))

    def _sync_drawer_visibility(self, focused_state):
        """单来源模式只显示该来源的卡片与设置；管理模式显示统一总开关与全部配置抽屉。"""
        if focused_state is None:
            self.master_box.setVisible(True)
            self.list_wrap.setVisible(False)
            self.ag_box.setVisible(True)
            self.cp_box.setVisible(True)
            self.ds_box.setVisible(True)
            self.cu_box.setVisible(True)
            self.agent_box.setVisible(True)
            self.net_box.setVisible(True)
            return
        self.master_box.setVisible(False)
        self.list_wrap.setVisible(True)
        kind = focused_state.get("kind")
        self.ag_box.setVisible(kind == "antigravity")
        self.cp_box.setVisible(kind == "copilot")
        self.ds_box.setVisible(kind == "deepseek")
        self.cu_box.setVisible(kind == "custom")
        self.agent_box.setVisible(False)
        self.net_box.setVisible(False)
        # 若 DeepSeek 密钥有错或未填，自动展开密钥框方便直接覆盖粘贴
        if kind == "deepseek" and focused_state.get("error_kind") in ("key", "nokey"):
            if not self.ds_box._expanded:
                self.ds_box.set_expanded(True)
        elif kind == "copilot" and focused_state.get("error_kind") in ("key", "nokey", "login"):
            if not self.cp_box._expanded:
                self.cp_box.set_expanded(True)

    @staticmethod
    def _short_state_badge(st):
        from .providers import win_value_text
        if not st:
            return "未启用", "tiny"
        if st.get("windows"):
            return win_value_text(st["windows"][0]), "good"
        kind = st.get("error_kind") or ""
        err = st.get("error") or "等待中"
        if kind in ("key", "nokey", "login", "expired", "verify"):
            return err, "warn"
        return err, "tiny"

    def _refresh_master_rows(self, all_states):
        from . import install_hooks
        try:
            st = install_hooks.hooks_status()
        except Exception:
            st = {"installed": False, "path_matches": False}
        connected = bool(st.get("installed")) and bool(st.get("path_matches", True))
        self._claude_connected = bool(st.get("installed"))
        if connected:
            self.claude_status_lab.setText("已连接")
            set_role(self.claude_status_lab, "good")
            self.claude_conn_btn.setText("断开")
        else:
            self.claude_status_lab.setText("未连接")
            set_role(self.claude_status_lab, "tiny")
            self.claude_conn_btn.setText("连接")

        codex_on = bool(getattr(self.pet, "codex_on", True))
        if self.codex_on.isChecked() != codex_on:
            self.codex_on.blockSignals(True)
            self.codex_on.setChecked(codex_on)
            self.codex_on.blockSignals(False)
        self.codex_status_lab.setText("已开启" if codex_on else "未启用")
        set_role(self.codex_status_lab, "good" if codex_on else "tiny")

        by_id = {s["id"]: s for s in all_states}
        ag_txt, ag_role = self._short_state_badge(by_id.get("antigravity"))
        self.ag_status_lab.setText(ag_txt)
        set_role(self.ag_status_lab, ag_role)
        ds_txt, ds_role = self._short_state_badge(by_id.get("deepseek"))
        self.ds_status_lab.setText(ds_txt)
        set_role(self.ds_status_lab, ds_role)
        cp_txt, cp_role = self._short_state_badge(by_id.get("copilot"))
        self.cp_status_lab.setText(cp_txt)
        set_role(self.cp_status_lab, cp_role)

        custom_confs = [c for c in self._confs() if c.get("kind") == "custom"]
        c_sig = tuple((c["id"], c.get("name", ""), self._short_state_badge(by_id.get(c["id"]))) for c in custom_confs)
        if c_sig != self._custom_list_sig:
            self._custom_list_sig = c_sig
            clear_layout(self.custom_list_lay)
            self.custom_list_wrap.setVisible(bool(custom_confs))
            if custom_confs:
                self.custom_list_lay.addWidget(make_label("已添加的自定义接口", "tiny"))
            from . import brand_icons
            for c in custom_confs:
                pid = c["id"]
                cname = c.get("name") or pid
                row = QHBoxLayout()
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(5)
                c_ico = QLabel()
                c_ico.setFixedSize(14, 14)
                c_ico.setPixmap(brand_icons.brand_pixmap("custom", 14, name=cname))
                row.addWidget(c_ico)
                row.addWidget(make_label(clip(cname, 14), "sub"))
                row.addStretch(1)
                txt, role = self._short_state_badge(by_id.get(pid))
                row.addWidget(make_label(txt, role))
                eb = QPushButton("编辑")
                eb.setObjectName("smallBtn")
                eb.setCursor(Qt.PointingHandCursor)
                eb.clicked.connect(lambda _=False, i=pid: self._edit_custom(i))
                row.addWidget(eb)
                db = QPushButton("删除")
                db.setObjectName("smallBtn")
                db.setCursor(Qt.PointingHandCursor)
                db.clicked.connect(lambda _=False, i=pid: self._remove(i))
                row.addWidget(db)
                self.custom_list_lay.addLayout(row)
            _sync_parent_scroll(self)

    def refresh(self):
        from .providers import mask_api_key, win_value_text
        from .providers.antigravity import SECRET_NAME as AG_SECRET
        from .providers.copilot import SECRET_NAME as CP_SECRET
        from .providers.deepseek import SECRET_NAME
        from .secret_store import WHERE_TEXT
        pet = self.pet
        all_states = [p.state() for p in pet.providers.values() if p.kind not in ("claude", "codex")]
        focused = next((s for s in all_states if s["id"] == self._focus), None) if self._focus else None
        if self._focus and focused is None:
            self._focus = ""
        shown_states = [focused] if focused is not None else []
        prev_master_vis = self.master_box.isVisible()
        self._sync_drawer_visibility(focused)

        sig = repr([(s["id"], s["error"], s["error_text"],
                     [(w.get("balance"), w.get("used"), w.get("detail")) for w in s["windows"]],
                     int((s.get("age") or 0) // 60)) for s in shown_states]) + "|" + self._focus
        layout_changed = (prev_master_vis != self.master_box.isVisible())
        if sig != self._sig:
            self._sig = sig
            clear_layout(self.list_lay)
            for st in shown_states:
                self.list_lay.addWidget(self._box(st))
            layout_changed = True

        has_ag = any(c["kind"] == "antigravity" for c in self._confs())
        if self.ag_on.isChecked() != has_ag:
            self.ag_on.blockSignals(True)
            self.ag_on.setChecked(has_ag)
            self.ag_on.blockSignals(False)
        if not self._oauth_busy:
            ag_cred = pet.secrets.get_json(AG_SECRET)
            ag_p = pet.providers.get("antigravity")
            if isinstance(ag_cred, dict) and ag_cred.get("access_token"):
                email = (ag_p.account_email if ag_p else "") or ag_cred.get("email") or "已登录"
                plan = f" · {ag_p.account_plan}" if ag_p and ag_p.account_plan else ""
                src = f" · {ag_p.last_source}" if ag_p and ag_p.last_source else ""
                self.ag_info.setText(f"{email}{plan}{src}")
                self.ag_drop_btn.setEnabled(True)
            else:
                src = ag_p.last_source if ag_p and ag_p.last_source else "本机自动读取 · 可选 Google 登录"
                self.ag_info.setText(src)
                self.ag_drop_btn.setEnabled(False)

        has_cp = any(c["kind"] == "copilot" for c in self._confs())
        if self.cp_on.isChecked() != has_cp:
            self.cp_on.blockSignals(True)
            self.cp_on.setChecked(has_cp)
            self.cp_on.blockSignals(False)
        raw_cp_tok = pet.secrets.get(CP_SECRET)
        cp_saved = bool(raw_cp_tok)
        cp_p = pet.providers.get("copilot")
        cp_bits = []
        if cp_saved:
            cp_bits.append(f"手动 Token：{mask_api_key(raw_cp_tok)}")
        elif cp_p and getattr(cp_p, "last_source", ""):
            cp_bits.append(cp_p.last_source)
        else:
            cp_bits.append("自动扫描本机登录（apps.json / hosts.json / gh CLI）")
        if cp_p and getattr(cp_p, "account_plan", ""):
            cp_bits.append(cp_p.account_plan)
        self.cp_info.setText(" · ".join(cp_bits))
        self.cp_del_btn.setEnabled(cp_saved)

        cp_st = next((s for s in all_states if s["id"] == "copilot"), None)
        if self._cp_verifying and cp_st is not None:
            if cp_st.get("ok") and cp_st.get("windows"):
                self._cp_verifying = False
                self._set_cp_msg(f"✓ 已连接 · {win_value_text(cp_st['windows'][0])}", "good")
            elif cp_st.get("error_kind") in ("key", "login", "net", "server", "rate", "parse"):
                self._cp_verifying = False
                err_detail = cp_st.get("error_text") or cp_st.get("error") or "连接失败"
                self._set_cp_msg(f"✗ {err_detail}", "warn")

        has_ds = any(c["kind"] == "deepseek" for c in self._confs())
        if self.ds_on.isChecked() != has_ds:
            self.ds_on.blockSignals(True)
            self.ds_on.setChecked(has_ds)
            self.ds_on.blockSignals(False)
        raw_ds_key = pet.secrets.get(SECRET_NAME)
        saved = bool(raw_ds_key)
        where = WHERE_TEXT.get(pet.secrets.last_where if saved else "", "")
        preview = mask_api_key(raw_ds_key) if saved else ""
        self.ds_where.setText((f"当前密钥：{preview} · {where}") if saved else "未保存密钥（粘贴后点「保存并测试」）")
        self.ds_del_btn.setEnabled(saved)

        # 验证反馈状态自动收口
        ds_st = next((s for s in all_states if s["id"] == "deepseek"), None)
        if self._ds_verifying and ds_st is not None:
            if ds_st.get("ok") and ds_st.get("windows"):
                self._ds_verifying = False
                self._set_ds_msg(f"✓ 验证通过 · 余额 {win_value_text(ds_st['windows'][0])}", "good")
            elif ds_st.get("error_kind") in ("key", "net", "server", "rate", "parse"):
                self._ds_verifying = False
                err_detail = ds_st.get("error_text") or ds_st.get("error") or "验证失败"
                self._set_ds_msg(f"✗ {err_detail}（直接粘贴新密钥即可覆盖）", "warn")

        self._refresh_master_rows(all_states)
        if layout_changed:
            _sync_parent_scroll(self)


class _FitScrollArea(QScrollArea):
    """始终把内容区宽度锁定在视口内，防止切换 QSS 主题后 Qt 6 把子控件撑宽截断右边界。"""

    def sync_width(self):
        w = self.widget()
        vw = self.viewport().width()
        if w is None or vw <= 0:
            return
        w.setMaximumWidth(vw)
        lay = w.layout()
        if lay is not None:
            lay.invalidate()
            lay.activate()
        w.resize(vw, max(w.sizeHint().height(), self.viewport().height()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.sync_width()


class _OverviewCard(QFrame):
    """总览页单个 AI 来源卡片：展示剩余额度/余额、双窗口进度条与重置倒计时，点击直接跳转详情页。"""

    def __init__(self, pid, panel_kind, st, on_open, on_action=None):
        super().__init__()
        self.setObjectName("row")
        self.setCursor(Qt.PointingHandCursor)
        self._on_open = lambda: on_open(pid, panel_kind)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(5)

        wins = st.get("windows") or []
        main = wins[0] if wins else None
        from . import brand_icons
        from .providers import win_value_text
        from .strip import short_age

        head = QHBoxLayout()
        head.setSpacing(6)
        name = (st.get("name") or pid).replace(" (AG)", "").strip()
        ico = QLabel()
        ico.setFixedSize(16, 16)
        ico.setPixmap(brand_icons.brand_pixmap(st.get("kind") or pid, 16, name=name))
        head.addWidget(ico)
        head.addWidget(make_label(name, "h"))
        age = short_age(st.get("age"))
        if age:
            head.addWidget(make_label(age, "tiny"))
        head.addStretch(1)
        if main is not None:
            val_lab = make_label(win_value_text(main), "h")
            lv = main.get("level") or "none"
            rgb = {"good": GOOD, "warn": WARN, "bad": BAD}.get(lv)
            if rgb is not None:
                val_lab.setStyleSheet("color: rgb(%d, %d, %d); font-weight: 700;" % rgb)
            head.addWidget(val_lab)
        else:
            head.addWidget(make_label(st.get("error") or "等待数据", "sub"))
        lay.addLayout(head)

        now = time.time()
        p_rgb = provider_rgb(st.get("kind") or pid)
        if len(wins) >= 2 and wins[0].get("frac") is not None and wins[1].get("frac") is not None:
            # 双窗口并排进度条（如 5小时 | 本周），信息更全且紧凑
            dual = QHBoxLayout()
            dual.setContentsMargins(0, 1, 0, 0)
            dual.setSpacing(10)
            for w in wins[:2]:
                col = QVBoxLayout()
                col.setSpacing(3)
                top_w = QHBoxLayout()
                top_w.setSpacing(4)
                lbl = (w.get("label") or "").replace(" · 全部模型", "")
                top_w.addWidget(make_label(lbl, "tiny"))
                top_w.addStretch(1)
                top_w.addWidget(make_label(win_value_text(w), "tiny"))
                col.addLayout(top_w)
                bar = Bar(5)
                lv = w.get("level") or "none"
                rgb = BAD if lv == "bad" else (WARN if lv == "warn" else p_rgb)
                bar.set(w["frac"], rgb)
                col.addWidget(bar)
                if w.get("resets_at") and w["resets_at"] > now:
                    col.addWidget(make_label(f"⏱ {fmt_hm(w['resets_at'] - now)}", "tiny"))
                dual.addLayout(col, 1)
            lay.addLayout(dual)
        elif main is not None and main.get("frac") is not None:
            bar = Bar(6)
            lv = main.get("level") or "none"
            rgb = BAD if lv == "bad" else (WARN if lv == "warn" else p_rgb)
            bar.set(main["frac"], rgb)
            lay.addWidget(bar)
            foot_bits = []
            if main.get("resets_at") and main["resets_at"] > now:
                foot_bits.append(f"⏱ {fmt_hm(main['resets_at'] - now)} 后重置")
            if main.get("detail"):
                foot_bits.append(str(main["detail"]))
            if foot_bits:
                lay.addWidget(make_label(" · ".join(foot_bits), "tiny", wrap=True))
        elif main is None and on_action is not None:
            act_row = QHBoxLayout()
            act_row.setSpacing(6)
            btn_text, btn_fn = on_action
            btn = QPushButton(btn_text)
            btn.setObjectName("smallBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False: btn_fn())
            act_row.addWidget(btn)
            act_row.addStretch(1)
            lay.addLayout(act_row)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._on_open()
            event.accept()


class OverviewPage(QWidget):
    """一屏总览页：按顶部额度条顺序汇总全部已启用的 AI 余额与剩余额度，宽屏自动切双列并附近期用量摘要。"""

    def __init__(self, pet, on_open, on_manage=None, on_dashboard=None):
        super().__init__()
        self.pet = pet
        self._on_open = on_open
        self._on_manage = on_manage
        self._on_dashboard = on_dashboard
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._sig = None
        self._wide = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.grid_lay = QGridLayout()
        self.grid_lay.setContentsMargins(0, 0, 0, 0)
        self.grid_lay.setHorizontalSpacing(8)
        self.grid_lay.setVerticalSpacing(8)
        self.list_lay = self.grid_lay
        lay.addLayout(self.grid_lay)

        self.spend_box, sb = make_box()
        sh = QHBoxLayout()
        sh.setSpacing(6)
        sh.addWidget(make_label("📈 用量摘要", "h"))
        sh.addStretch(1)
        self.dashboard_btn = QPushButton("📊 统一统计 →")
        self.dashboard_btn.setObjectName("smallBtn")
        self.dashboard_btn.setCursor(Qt.PointingHandCursor)
        self.dashboard_btn.clicked.connect(self._open_dashboard)
        sh.addWidget(self.dashboard_btn)
        sb.addLayout(sh)
        self.spend_label = make_label("", "sub", wrap=True)
        sb.addWidget(self.spend_label)
        self.spend_box.hide()
        lay.addWidget(self.spend_box)

        self.tip = make_label("点卡片进详情 · 右键顶部栏调序与切换停靠位置", "tiny", wrap=True)
        lay.addWidget(self.tip)
        lay.addStretch(1)

    def _open_dashboard(self):
        if callable(self._on_dashboard):
            self._on_dashboard()
        else:
            panel = getattr(self.pet, "panel", None)
            if panel is not None and hasattr(panel, "show_dashboard"):
                panel.show_dashboard()

    def set_wide(self, wide):
        w = bool(wide)
        if w != self._wide:
            self._wide = w
            self._sig = None
            self.refresh()

    def _ordered_states(self):
        now = time.time()
        provs = getattr(self.pet, "providers", {}) or {}
        active = {}
        for pid, p in provs.items():
            st = p.state(now)
            if st.get("error_kind") == "off":
                continue
            active[pid] = (p, st)
        strip = getattr(self.pet, "strip", None)
        ids = strip.prefs.arrange(list(active)) if strip is not None else list(active)
        return [(pid, active[pid][0], active[pid][1]) for pid in ids if pid in active]

    def _action_for(self, pid, p, st):
        kind = getattr(p, "kind", "")
        if kind == "claude":
            try:
                from . import install_hooks
                if not install_hooks.is_hooks_installed():
                    return ("⚡ 一键连接 Claude Code", lambda: getattr(self.pet, "connect_claude_hooks", lambda: None)())
            except Exception:
                pass
            return ("↻ 刷新额度", lambda: p.refresh(force=True))
        if kind in ("deepseek", "antigravity", "custom"):
            return ("🔑 前往配置", lambda k=pid: self._on_open(k, "providers"))
        return ("↻ 刷新", lambda: p.refresh(force=True))

    def _refresh_spend_summary(self):
        bits = []
        usage = getattr(self.pet, "usage", None)
        loc = getattr(usage, "local", None) if usage is not None else None
        if isinstance(loc, dict) and loc.get("ready"):
            td = loc.get("r1") or loc.get("today") or {}
            wk = loc.get("r7") or loc.get("week") or {}
            mo = loc.get("rmonth") or {}
            c_today = float(td.get("cost") or 0.0)
            t_today = int(td.get("tokens") or 0)
            c_week = float(wk.get("cost") or 0.0)
            t_week = int(wk.get("tokens") or 0)
            c_mo = float(mo.get("cost") or 0.0)
            if c_today > 0 or t_today > 0 or c_week > 0 or t_week > 0:
                line = f"Claude  今日 {fmt_money(c_today)} ({fmt_tokens(t_today)}) · 7天 {fmt_money(c_week)} ({fmt_tokens(t_week)})"
                if c_mo > 0:
                    line += f" · 本月 {fmt_money(c_mo)}"
                bits.append(line)
        codex = getattr(self.pet, "codex", None)
        cloc = getattr(codex, "local", None) if codex is not None else None
        if isinstance(cloc, dict) and cloc.get("ready"):
            ctd = cloc.get("r1") or {}
            cwk = cloc.get("r7") or cloc.get("week") or {}
            t1 = int(ctd.get("tokens") or 0)
            t7 = int(cwk.get("tokens") or 0)
            if t1 > 0 or t7 > 0:
                bits.append(f"Codex  今日 {fmt_tokens(t1)} · 7天 {fmt_tokens(t7)}")
        if bits:
            self.spend_label.setText("\n".join(bits))
            self.spend_box.show()
        else:
            self.spend_box.hide()

    def refresh(self):
        self._refresh_spend_summary()
        items = self._ordered_states()
        cols = 2 if (self._wide and len(items) >= 2) else 1
        sig = (
            cols,
            tuple(
                (
                    pid,
                    st.get("error"),
                    tuple((w.get("label"), w.get("used"), w.get("balance"), w.get("unit"), w.get("level"))
                          for w in (st.get("windows") or [])[:2]),
                )
                for pid, _p, st in items
            ),
        )
        if sig == self._sig:
            return
        self._sig = sig
        clear_layout(self.grid_lay)
        if not items:
            box, bl = make_box()
            bl.addWidget(make_label("暂无已启用的 AI 来源", "h"))
            bl.addWidget(make_label("点击下方添加来源，或在设置中连接 Claude Code。", "sub", wrap=True))
            if self._on_manage:
                btn = QPushButton("＋ 添加额度来源")
                btn.setObjectName("primary")
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False: self._on_manage())
                bl.addWidget(btn)
            self.grid_lay.addWidget(box, 0, 0)
            return
        for idx, (pid, p, st) in enumerate(items):
            panel_kind = st.get("panel") or ("providers" if p.kind not in ("claude", "codex") else p.kind)
            act = self._action_for(pid, p, st) if not (st.get("windows") or []) else None
            card = _OverviewCard(pid, panel_kind, st, self._on_open, on_action=act)
            self.grid_lay.addWidget(card, idx // cols, idx % cols)


class SettingsPage(QWidget):
    """分组清晰的统一设置工作区：支持小卡片（顶部胶囊导航）与大窗口（左侧固定栏导航）无缝切换。"""

    SECTIONS = (
        ("look",   "🎨 外观与皮肤", "🎨 外观"),
        ("pet",    "🐾 行为与动作", "🐾 行为"),
        ("strip",  "📊 顶部余额栏", "📊 顶栏"),
        ("ai",     "🤖 AI 与审批",  "🤖 AI"),
        ("alerts", "🔔 提醒与热键", "🔔 提醒"),
        ("system", "💾 备份与更新", "💾 系统"),
    )

    _PREVIEW_STATES = (
        ("idle", "待机"),
        ("thinking", "思考"),
        ("working", "干活"),
        ("waiting", "等确认"),
        ("done", "完成"),
        ("failed", "报错"),
        ("sleeping", "打盹"),
    )

    def __init__(self, pet, on_toggle_mode=None, on_open_providers=None):
        super().__init__()
        self.pet = pet
        self._on_toggle_mode = on_toggle_mode
        self._on_open_providers = on_open_providers
        self.setAcceptDrops(True)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self._strip_order_sig = None
        self._slot_sig = None
        self._claude_connected = False
        self._wide = False
        self._current_section = "look"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # ---- 窄屏顶部 2×3 分区胶囊栏 ----
        self.pill_wrap = QWidget()
        self.pill_wrap.setAutoFillBackground(False)
        pill_grid = QGridLayout(self.pill_wrap)
        pill_grid.setContentsMargins(0, 0, 0, 0)
        pill_grid.setHorizontalSpacing(4)
        pill_grid.setVerticalSpacing(4)
        self._pill_btns = {}
        for idx, (key, full_label, short_label) in enumerate(self.SECTIONS):
            pb = QPushButton(short_label)
            pb.setObjectName("navPill")
            pb.setCheckable(True)
            pb.setToolTip(full_label)
            pb.setCursor(Qt.PointingHandCursor)
            pb.clicked.connect(lambda _=False, k=key: self.select_section(k))
            self._pill_btns[key] = pb
            pill_grid.addWidget(pb, idx // 3, idx % 3)
        root.addWidget(self.pill_wrap)

        # ---- 主体行：宽屏左侧固定导航 + 右侧独立滚动内容区 ----
        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(10)

        self.nav_side = QFrame()
        self.nav_side.setObjectName("navSide")
        self.nav_side.setFixedWidth(164)
        side_lay = QVBoxLayout(self.nav_side)
        side_lay.setContentsMargins(8, 10, 8, 10)
        side_lay.setSpacing(4)
        side_lay.addWidget(make_label("设置分类", "tiny"))
        self._side_btns = {}
        for key, full_label, _short in self.SECTIONS:
            sb = QPushButton(full_label)
            sb.setObjectName("navBtn")
            sb.setCheckable(True)
            sb.setCursor(Qt.PointingHandCursor)
            sb.clicked.connect(lambda _=False, k=key: self.select_section(k))
            self._side_btns[key] = sb
            side_lay.addWidget(sb)
        side_lay.addStretch(1)
        self.side_mode_btn = self._btn("切回小窗", lambda: self._set_panel_mode("compact"))
        side_lay.addWidget(self.side_mode_btn)
        self.nav_side.hide()
        body_row.addWidget(self.nav_side)

        self.content_scroll = _FitScrollArea()
        self.content_scroll.setWidgetResizable(True)
        self.content_scroll.setFrameShape(QFrame.NoFrame)
        self.content_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.content_scroll.viewport().setAutoFillBackground(False)
        self.content_scroll.viewport().setStyleSheet("QWidget#qt_scrollarea_viewport { background: transparent; }")

        holder = QWidget()
        holder.setObjectName("holder")
        holder.setAutoFillBackground(False)
        holder.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 4, 0)
        hl.setSpacing(0)

        self.section_stack = QStackedWidget()
        self.section_stack.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        hl.addWidget(self.section_stack)
        self.content_scroll.setWidget(holder)
        holder.setAutoFillBackground(False)
        body_row.addWidget(self.content_scroll, 1)
        root.addLayout(body_row, 1)

        self._section_index = {}
        self._build_look_section()
        self._build_pet_section()
        self._build_strip_section()
        self._build_ai_section()
        self._build_alerts_section()
        self._build_system_section()
        self.select_section("look")

    def _add_section_page(self, key):
        page = QWidget()
        page.setAutoFillBackground(False)
        page.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        idx = self.section_stack.addWidget(page)
        self._section_index[key] = idx
        return lay

    # ---- 分区 1：外观与皮肤 ----
    def _build_look_section(self):
        lay = self._add_section_page("look")

        theme_box, tb = make_box()
        tb.addWidget(make_label("主题与玻璃风格", "h"))
        tg = QGridLayout()
        tg.setContentsMargins(0, 2, 0, 2)
        tg.setHorizontalSpacing(6)
        tg.setVerticalSpacing(6)
        def _choice_btn(label, fn):
            b = QPushButton(label)
            b.setObjectName("navPill")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False: fn())
            return b

        self.theme_light = _choice_btn("☀ 浅粉", lambda: self._set_theme("light"))
        self.theme_dark = _choice_btn("☾ 暗夜粉", lambda: self._set_theme("dark"))
        self.theme_glass_dark = _choice_btn("◈ 玻璃深", lambda: self._set_theme("glass_dark"))
        self.theme_glass_light = _choice_btn("◇ 玻璃浅", lambda: self._set_theme("glass_light"))
        self.theme_glass_dark.setToolTip("Apple iOS / macOS 磨砂液态玻璃（深色半透明）")
        self.theme_glass_light.setToolTip("Apple iOS / macOS 磨砂液态玻璃（浅色半透明）")
        tg.addWidget(self.theme_light, 0, 0)
        tg.addWidget(self.theme_dark, 0, 1)
        tg.addWidget(self.theme_glass_dark, 1, 0)
        tg.addWidget(self.theme_glass_light, 1, 1)
        tb.addLayout(tg)

        self.glass_opacity_wrap = QWidget()
        self.glass_opacity_wrap.setAutoFillBackground(False)
        go_row = QHBoxLayout(self.glass_opacity_wrap)
        go_row.setContentsMargins(0, 2, 0, 2)
        go_row.setSpacing(8)
        go_row.addWidget(make_label("玻璃不透明度", "sub"))
        self.glass_opacity_slider = QSlider(Qt.Horizontal)
        self.glass_opacity_slider.setRange(GLASS_OPACITY_MIN, GLASS_OPACITY_MAX)
        self.glass_opacity_slider.setSingleStep(1)
        self.glass_opacity_slider.setPageStep(5)
        self.glass_opacity_slider.setValue(get_glass_opacity())
        self.glass_opacity_slider.setCursor(Qt.PointingHandCursor)
        self.glass_opacity_slider.setToolTip("调节「玻璃深 / 玻璃浅」下所有浮窗的磨砂不透明度（5%~95%，越小越清透，建议 15%~45%）")
        self.glass_opacity_slider.valueChanged.connect(self._on_glass_opacity)
        go_row.addWidget(self.glass_opacity_slider, 1)
        self.glass_opacity_lab = make_label(f"{get_glass_opacity()}%", "tiny")
        self.glass_opacity_lab.setMinimumWidth(40)
        self.glass_opacity_lab.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        go_row.addWidget(self.glass_opacity_lab)
        tb.addWidget(self.glass_opacity_wrap)

        row_mode = QHBoxLayout()
        row_mode.setSpacing(6)
        row_mode.addWidget(make_label("窗口", "sub"))
        self.mode_compact_btn = _choice_btn("小卡片", lambda: self._set_panel_mode("compact"))
        self.mode_wide_btn = _choice_btn("大窗口", lambda: self._set_panel_mode("wide"))
        row_mode.addWidget(self.mode_compact_btn)
        row_mode.addWidget(self.mode_wide_btn)
        row_mode.addStretch(1)
        row_mode.addWidget(make_label("缩放", "sub"))
        self.scale_cb = QComboBox()
        self.scale_cb.setMinimumWidth(0)
        for s in (0.35, 0.5, 0.7, 0.9, 1.15):
            self.scale_cb.addItem(f"{int(s * 100)}%", s)
        self.scale_cb.currentIndexChanged.connect(self._on_scale)
        row_mode.addWidget(self.scale_cb)
        tb.addLayout(row_mode)

        self.chk_sharp = self._chk("像素锐利缩放（像素画更清晰）", lambda on: self._call("set_pixel_sharp", on))
        self.chk_sharp.setToolTip("邻近插值缩放，像素画不发糊")
        tb.addWidget(self.chk_sharp)
        lay.addWidget(theme_box)

        skin_box, sb = make_box()
        sb.addWidget(make_label("角色皮肤与动作素材", "h"))
        skin_row = QHBoxLayout()
        skin_row.setSpacing(6)
        skin_row.addWidget(make_label("皮肤", "sub"))
        self.skin_cb = QComboBox()
        self.skin_cb.setMinimumWidth(0)
        self.skin_cb.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.skin_cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.skin_cb.currentIndexChanged.connect(self._on_skin)
        skin_row.addWidget(self.skin_cb, 1)
        self.rename_skin_btn = self._btn("改名", lambda: self._call("rename_current_skin", self.skin_cb.currentData()))
        self.rename_skin_btn.setToolTip("重命名当前皮肤（内置皮肤将另存为自定义皮肤）")
        skin_row.addWidget(self.rename_skin_btn)
        self.del_skin_btn = self._btn("删除", lambda: self._call("delete_skin", self.skin_cb.currentData()))
        self.del_skin_btn.setToolTip("删除当前自定义皮肤")
        skin_row.addWidget(self.del_skin_btn)
        sb.addLayout(skin_row)

        sb.addWidget(make_label("点下方动作图直接替换，或将精灵表 / GIF / 皮肤文件夹拖入窗口", "tiny", wrap=True))
        from .animator import SKIN_SLOTS
        self.skin_slot_btns = {}
        slot_grid = QGridLayout()
        slot_grid.setContentsMargins(0, 2, 0, 2)
        slot_grid.setHorizontalSpacing(6)
        slot_grid.setVerticalSpacing(6)
        for idx, (fname, label, tip) in enumerate(SKIN_SLOTS):
            btn = QToolButton()
            btn.setObjectName("slotBtn")
            btn.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            btn.setIconSize(QSize(40, 40))
            btn.setText(label)
            btn.setToolTip(f"{label}：{tip}\n点击直接选择图片替换")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumWidth(0)
            btn.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            btn.setMinimumHeight(72)
            btn.clicked.connect(lambda _=False, f=fname, lb=label: self._call("replace_skin_slot_interactive", f, lb))
            self.skin_slot_btns[fname] = btn
            slot_grid.addWidget(btn, idx // 3, idx % 3)
        sb.addLayout(slot_grid)

        art_grid = QGridLayout()
        art_grid.setContentsMargins(0, 2, 0, 0)
        art_grid.setHorizontalSpacing(6)
        art_grid.setVerticalSpacing(6)
        reload_btn = self._btn("↻ 重新加载", lambda: self._call("reload_assets"))
        reload_btn.setToolTip("重新加载素材")
        for idx, b in enumerate((
            self._btn("📦 导出皮肤包", lambda: self._call("export_skin_package_interactive", self.skin_cb.currentData())),
            self._btn("📥 导入皮肤包", lambda: self._call("import_skin_package_interactive")),
            self._btn("✨ 切精灵表", lambda: self._call("import_sprite_sheet")),
            self._btn("📁 导入文件夹", lambda: self._call("import_skin_folder")),
            self._btn("📂 素材目录", lambda: self._call("open_assets_dir")),
            reload_btn,
        )):
            art_grid.addWidget(b, idx // 2, idx % 2)
        sb.addLayout(art_grid)
        lay.addWidget(skin_box)
        lay.addStretch(1)

    # ---- 分区 2：行为与动作 ----
    def _build_pet_section(self):
        lay = self._add_section_page("pet")

        act_box, ab = make_box()
        ah = QHBoxLayout()
        ah.setSpacing(6)
        ah.addWidget(make_label("🎬 实时动作状态与试看", "h"))
        ah.addStretch(1)
        self.live_state_chip = make_label("待机", "chip")
        ah.addWidget(self.live_state_chip)
        ab.addLayout(ah)
        ab.addWidget(make_label("有 Claude Code / Codex 会话运行时自动切到对应动作；点下面按钮可随时试看每个表情", "tiny", wrap=True))
        pg = QGridLayout()
        pg.setContentsMargins(0, 2, 0, 0)
        pg.setHorizontalSpacing(5)
        pg.setVerticalSpacing(5)
        for idx, (st_key, st_label) in enumerate(self._PREVIEW_STATES):
            b = self._btn(st_label, lambda k=st_key: self._call("preview_state", k))
            b.setToolTip(f"立即试看「{st_label}」动作（3 秒后自动恢复）")
            pg.addWidget(b, idx // 4, idx % 4)
        ab.addLayout(pg)
        lay.addWidget(act_box)

        beh_box, bb = make_box()
        bb.addWidget(make_label("🐾 桌面显示与移动", "h"))
        bg = QGridLayout()
        bg.setContentsMargins(0, 2, 0, 2)
        bg.setHorizontalSpacing(10)
        bg.setVerticalSpacing(6)
        self.chk_on_top = self._toggle_chk("总在最前", "on_top", "on_top")
        self.chk_bubble = self._toggle_chk("显示气泡", "bubble_on", "bubble")
        self.chk_hud = self._toggle_chk("悬停血条", "hud_on", "hud")
        self.chk_walk_art = self._toggle_chk("跑步动画", "use_walk_art", "walk_art")
        self.chk_wander = self._toggle_chk("自己溜达", "wander_on", "wander")
        self.chk_follow = self._toggle_chk("跟随鼠标", "follow_on", "follow")
        self.chk_physics = self._toggle_chk("可抛掷", "physics_on", "physics")
        for idx, cb in enumerate((
            self.chk_on_top, self.chk_bubble,
            self.chk_hud, self.chk_walk_art,
            self.chk_wander, self.chk_follow,
            self.chk_physics,
        )):
            bg.addWidget(cb, idx // 2, idx % 2)
        bb.addLayout(bg)
        pos_row = QHBoxLayout()
        pos_row.setSpacing(6)
        pos_row.addWidget(self._btn("↘ 桌宠归位到右下角", lambda: self._call("reset_position")))
        pos_row.addStretch(1)
        bb.addLayout(pos_row)
        lay.addWidget(beh_box)

        foc_box, fb = make_box()
        fb.addWidget(make_label("⏱ 番茄专注计时", "h"))
        focus_row = QHBoxLayout()
        focus_row.setSpacing(6)
        focus_row.addWidget(make_label("专注时长", "sub"))
        self.focus_cb = QComboBox()
        self.focus_cb.setMinimumWidth(0)
        self.focus_cb.addItem("关闭", 0)
        for m in (15, 25, 45, 60):
            self.focus_cb.addItem(f"{m} 分钟", m)
        self.focus_cb.currentIndexChanged.connect(self._on_focus)
        focus_row.addWidget(self.focus_cb)
        self.focus_status = make_label("", "tiny")
        focus_row.addWidget(self.focus_status, 1)
        fb.addLayout(focus_row)
        lay.addWidget(foc_box)
        lay.addStretch(1)

    # ---- 分区 3：顶部余额栏 ----
    def _build_strip_section(self):
        lay = self._add_section_page("strip")

        sw_box, sb = make_box()
        sb.addWidget(make_label("📊 顶部 / 边缘额度栏", "h"))
        sg = QGridLayout()
        sg.setContentsMargins(0, 2, 0, 2)
        sg.setHorizontalSpacing(10)
        sg.setVerticalSpacing(6)
        self.chk_strip = self._chk("开启额度栏", lambda on: self._call("set_strip_on", on))
        self.chk_strip_hide = self._chk("贴边自动收起", self._on_strip_auto_hide)
        self.chk_strip_cd = self._chk("重置倒计时", self._on_strip_countdown)
        self.chk_strip_today = self._chk("今日用量", self._on_strip_today)
        self.chk_strip_sess = self._chk("活跃会话", self._on_strip_sessions)
        sg.addWidget(self.chk_strip, 0, 0)
        sg.addWidget(self.chk_strip_hide, 0, 1)
        sg.addWidget(self.chk_strip_cd, 1, 0)
        sg.addWidget(self.chk_strip_today, 1, 1)
        sg.addWidget(self.chk_strip_sess, 2, 0)
        sb.addLayout(sg)

        style_row = QHBoxLayout()
        style_row.setSpacing(6)
        style_row.addWidget(make_label("样式", "sub"))
        self.strip_ring_btn = self._btn("◎ 灵动圆环", lambda: self._on_strip_style("ring"))
        self.strip_classic_btn = self._btn("▬ 经典细条", lambda: self._on_strip_style("classic"))
        style_row.addWidget(self.strip_ring_btn)
        style_row.addWidget(self.strip_classic_btn)
        style_row.addStretch(1)
        sb.addLayout(style_row)

        dock_row = QHBoxLayout()
        dock_row.setSpacing(6)
        dock_row.addWidget(make_label("停靠", "sub"))
        self.strip_dock_top = self._btn("顶部", lambda: self._on_strip_dock("top"))
        self.strip_dock_right = self._btn("右侧边缘", lambda: self._on_strip_dock("right"))
        self.strip_dock_left = self._btn("左侧边缘", lambda: self._on_strip_dock("left"))
        dock_row.addWidget(self.strip_dock_top)
        dock_row.addWidget(self.strip_dock_right)
        dock_row.addWidget(self.strip_dock_left)
        dock_row.addStretch(1)
        sb.addLayout(dock_row)

        size_row = QHBoxLayout()
        size_row.setSpacing(6)
        size_row.addWidget(make_label("尺寸", "sub"))
        self.strip_size_sm = self._btn("小 · 扁平", lambda: self._on_strip_size("sm"))
        self.strip_size_md = self._btn("中 · 标准", lambda: self._on_strip_size("md"))
        self.strip_size_lg = self._btn("大 · 醒目", lambda: self._on_strip_size("lg"))
        size_row.addWidget(self.strip_size_sm)
        size_row.addWidget(self.strip_size_md)
        size_row.addWidget(self.strip_size_lg)
        size_row.addStretch(1)
        sb.addLayout(size_row)
        lay.addWidget(sw_box)

        ord_box, ob = make_box()
        ob.addWidget(make_label("↕ 排序与显隐", "h"))
        self.strip_order_hint = make_label("勾选显示的平台，↑↓ 调整顺序", "tiny", wrap=True)
        ob.addWidget(self.strip_order_hint)
        self.strip_order_wrap = QWidget()
        self.strip_order_wrap.setAutoFillBackground(False)
        so_lay = QVBoxLayout(self.strip_order_wrap)
        so_lay.setContentsMargins(0, 2, 0, 2)
        so_lay.setSpacing(4)
        self.strip_order_lay = QVBoxLayout()
        self.strip_order_lay.setContentsMargins(0, 0, 0, 0)
        self.strip_order_lay.setSpacing(4)
        so_lay.addLayout(self.strip_order_lay)
        self.strip_order_wrap.hide()
        ob.addWidget(self.strip_order_wrap)
        self.strip_off_note = make_label("请先开启上方的「开启顶部额度条」，即可在这里自定义顺序。", "sub", wrap=True)
        ob.addWidget(self.strip_off_note)
        lay.addWidget(ord_box)
        lay.addStretch(1)

    # ---- 分区 4：AI 与审批 ----
    def _build_ai_section(self):
        lay = self._add_section_page("ai")

        conn_box, cb = make_box()
        cb.addWidget(make_label("AI 助手连接与平台管理", "h"))
        conn_row = QHBoxLayout()
        conn_row.setSpacing(6)
        self.claude_conn_label = make_label("⚪ Claude Code 未连接", "sub")
        conn_row.addWidget(self.claude_conn_label, 1)
        self.claude_conn_btn = self._btn("⚡ 一键连接", self._on_claude_conn)
        conn_row.addWidget(self.claude_conn_btn)
        cb.addLayout(conn_row)

        ag = QGridLayout()
        ag.setContentsMargins(0, 4, 0, 0)
        ag.setHorizontalSpacing(10)
        ag.setVerticalSpacing(6)
        self.chk_codex = self._toggle_chk("跟随 Codex 会话", "codex_on", "codex")
        self.chk_autowake = self._chk("会话自动唤醒桌宠", lambda on: self._call("set_autowake", on))
        ag.addWidget(self.chk_codex, 0, 0)
        ag.addWidget(self.chk_autowake, 0, 1)
        cb.addLayout(ag)

        self.open_providers_btn = self._btn("管理全部 AI 平台与 API 密钥（总开关）→", self._open_providers_page)
        cb.addWidget(self.open_providers_btn)
        lay.addWidget(conn_box)

        ap_box, ab = make_box()
        ab.addWidget(make_label("🛡 桌宠审批与会话管理", "h"))
        self.chk_approvals = self._toggle_chk("桌宠直接弹出审批卡片", "approvals_on", "approvals")
        self.chk_approvals.setToolTip("允许直接在桌宠卡片上点允许 / 拒绝 Claude Code 权限请求")
        ab.addWidget(self.chk_approvals)
        t_grid = QGridLayout()
        t_grid.setContentsMargins(0, 2, 0, 0)
        t_grid.setHorizontalSpacing(8)
        t_grid.setVerticalSpacing(6)
        t_grid.addWidget(make_label("审批超时", "sub"), 0, 0)
        self.wait_cb = QComboBox()
        self.wait_cb.setMinimumWidth(0)
        for sec, label in ((60, "1 分钟"), (120, "2 分钟"), (300, "5 分钟"), (0, "不取消")):
            self.wait_cb.addItem(label, sec)
        self.wait_cb.currentIndexChanged.connect(self._on_wait)
        t_grid.addWidget(self.wait_cb, 0, 1)
        t_grid.addWidget(make_label("闲置收起", "sub"), 1, 0)
        self.clean_cb = QComboBox()
        self.clean_cb.setMinimumWidth(0)
        for mins, label in ((15, "15 分"), (30, "30 分"), (60, "1 小时"), (0, "不收起")):
            self.clean_cb.addItem(label, mins)
        self.clean_cb.currentIndexChanged.connect(self._on_clean)
        t_grid.addWidget(self.clean_cb, 1, 1)
        t_grid.setColumnStretch(1, 1)
        ab.addLayout(t_grid)
        lay.addWidget(ap_box)

        # 默认折叠的底层进阶选项
        self.advanced_box = CollapsibleBox("🔧 底层抓取与进阶选项", expanded=False)
        adv = self.advanced_box.body_lay
        adv_g = QGridLayout()
        adv_g.setContentsMargins(0, 0, 0, 2)
        adv_g.setHorizontalSpacing(10)
        adv_g.setVerticalSpacing(6)
        self.chk_fetch = self._toggle_chk("官方额度抓取", "fetch_quota_on", "fetch_quota")
        self.chk_cli_fb = self._toggle_chk("CLI 兜底读取", "cli_fallback_on", "cli_fallback")
        self.chk_sync = self._chk("主电脑同步中心", lambda on: self._call("set_sync_hub", on))
        adv_g.addWidget(self.chk_fetch, 0, 0)
        adv_g.addWidget(self.chk_cli_fb, 0, 1)
        adv_g.addWidget(self.chk_sync, 1, 0)
        adv.addLayout(adv_g)

        sync_grid = QGridLayout()
        sync_grid.setContentsMargins(0, 2, 0, 0)
        sync_grid.setHorizontalSpacing(6)
        sync_grid.setVerticalSpacing(6)
        self.sync_info_btn = self._btn("🔑 地址密钥", lambda: self._call("show_sync_info"))
        self.sync_rot_btn = self._btn("↻ 重置密钥", lambda: self._call("rotate_sync_secret"))
        sync_grid.addWidget(self.sync_info_btn, 0, 0)
        sync_grid.addWidget(self.sync_rot_btn, 0, 1)
        sync_grid.addWidget(self._btn("📂 外部目录", lambda: self._call("add_extra_root")), 1, 0)
        adv.addLayout(sync_grid)
        lay.addWidget(self.advanced_box)
        lay.addStretch(1)

    # ---- 分区 5：提醒与热键 ----
    def _build_alerts_section(self):
        lay = self._add_section_page("alerts")

        al_box, ab = make_box()
        ab.addWidget(make_label("🔔 提醒、感知与隐私", "h"))
        ag = QGridLayout()
        ag.setContentsMargins(0, 2, 0, 2)
        ag.setHorizontalSpacing(10)
        ag.setVerticalSpacing(6)
        self.chk_dnd = self._toggle_chk("勿扰模式", "dnd", "dnd")
        self.chk_privacy = self._toggle_chk("隐私模式", "privacy", "privacy")
        self.chk_privacy.setToolTip("气泡和面板中隐藏具体命令、文件名和回复内容")
        self.chk_qalert = self._toggle_chk("额度提醒", "quota_alerts_on", "quota_alerts")
        self.chk_qalert.setToolTip("额度低额或回满时发出气泡提醒")
        self.chk_ambient = self._toggle_chk("本地感知", "ambient_on", "ambient")
        self.chk_ambient.setToolTip("感知电脑 CPU 忙碌或离开自动打盹")
        self.chk_sit = self._toggle_chk("久坐提醒", "sit_reminder_on", "sit_reminder")
        self.chk_sound = self._toggle_chk("提示音", "sound_on", "sound")
        self.chk_sound.setToolTip("任务完成或等待确认时播放轻提示音")
        for idx, cb in enumerate((
            self.chk_dnd, self.chk_privacy,
            self.chk_qalert, self.chk_ambient,
            self.chk_sit, self.chk_sound,
        )):
            ag.addWidget(cb, idx // 2, idx % 2)
        ab.addLayout(ag)

        # 定时静音时段（Quiet Hours）
        qh_row = QHBoxLayout()
        qh_row.setSpacing(6)
        self.chk_quiet_hours = self._chk("🌙 定时静音", lambda on: self._call("set_quiet_hours", on, None, None))
        self.chk_quiet_hours.setToolTip("设定免打扰时段（如 23:00–08:00），期间自动静音并暂停久坐/深夜气泡")
        qh_row.addWidget(self.chk_quiet_hours)
        self.quiet_start_cb = QComboBox()
        self.quiet_start_cb.setMinimumWidth(0)
        self.quiet_end_cb = QComboBox()
        self.quiet_end_cb.setMinimumWidth(0)
        for h in range(24):
            self.quiet_start_cb.addItem(f"{h:02d}:00", h)
            self.quiet_end_cb.addItem(f"{h:02d}:00", h)
        self.quiet_start_cb.currentIndexChanged.connect(self._on_quiet_hours)
        self.quiet_end_cb.currentIndexChanged.connect(self._on_quiet_hours)
        qh_row.addWidget(self.quiet_start_cb)
        qh_row.addWidget(make_label("至", "tiny"))
        qh_row.addWidget(self.quiet_end_cb)
        qh_row.addStretch(1)
        ab.addLayout(qh_row)
        lay.addWidget(al_box)

        # 台词性格与自定义提示音
        dl_box, db = make_box()
        db.addWidget(make_label("💬 台词性格与自定义音效", "h"))
        from .dialogue import BUILTIN_PACKS
        drow = QHBoxLayout()
        drow.setSpacing(6)
        drow.addWidget(make_label("台词风格", "sub"))
        self.dialogue_cb = QComboBox()
        self.dialogue_cb.setMinimumWidth(0)
        for pk, plab in BUILTIN_PACKS:
            self.dialogue_cb.addItem(plab, pk)
        self.dialogue_cb.currentIndexChanged.connect(self._on_dialogue_pack)
        drow.addWidget(self.dialogue_cb, 1)
        db.addLayout(drow)

        dact = QHBoxLayout()
        dact.setSpacing(6)
        dact.addWidget(self._btn("📥 导入台词 JSON", lambda: self._call("import_dialogue_pack_interactive")))
        dact.addWidget(self._btn("📄 导出模板", lambda: self._call("export_dialogue_template_interactive")))
        dact.addStretch(1)
        db.addLayout(dact)

        sd_row = QHBoxLayout()
        sd_row.setSpacing(5)
        sd_row.addWidget(make_label("完成音", "sub"))
        self.sound_done_lab = make_label("系统默认", "tiny")
        sd_row.addWidget(self.sound_done_lab, 1)
        sd_row.addWidget(self._btn("选 WAV", lambda: self._call("choose_custom_sound", "done")))
        sd_row.addWidget(self._btn("试听", lambda: self._call("test_sound", "done")))
        sd_row.addWidget(self._btn("默认", lambda: self._call("clear_custom_sound", "done")))
        db.addLayout(sd_row)

        sw_row = QHBoxLayout()
        sw_row.setSpacing(5)
        sw_row.addWidget(make_label("等待音", "sub"))
        self.sound_wait_lab = make_label("系统默认", "tiny")
        sw_row.addWidget(self.sound_wait_lab, 1)
        sw_row.addWidget(self._btn("选 WAV", lambda: self._call("choose_custom_sound", "waiting")))
        sw_row.addWidget(self._btn("试听", lambda: self._call("test_sound", "waiting")))
        sw_row.addWidget(self._btn("默认", lambda: self._call("clear_custom_sound", "waiting")))
        db.addLayout(sw_row)
        lay.addWidget(dl_box)

        hk_box, hb = make_box()
        hb.addWidget(make_label("⌨ 全局快捷键（老板键）", "h"))
        from .hotkeys import BOSS_KEY_CHOICES, DND_KEY_CHOICES, PET_HIDE_KEY_CHOICES, THEME_KEY_CHOICES
        boss_row = QHBoxLayout()
        boss_row.setSpacing(6)
        boss_row.addWidget(make_label("隐藏 / 呼出", "sub"))
        self.boss_key_cb = QComboBox()
        self.boss_key_cb.setMinimumWidth(0)
        for spec, label in BOSS_KEY_CHOICES:
            self.boss_key_cb.addItem(label, spec)
        self.boss_key_cb.currentIndexChanged.connect(lambda _=0: self._on_hotkey("boss", self.boss_key_cb))
        boss_row.addWidget(self.boss_key_cb, 1)
        boss_row.addWidget(self._btn("测试", lambda: self._call("toggle_boss_hide")))
        hb.addLayout(boss_row)

        dnd_row = QHBoxLayout()
        dnd_row.setSpacing(6)
        dnd_row.addWidget(make_label("快捷勿扰", "sub"))
        self.dnd_key_cb = QComboBox()
        self.dnd_key_cb.setMinimumWidth(0)
        for spec, label in DND_KEY_CHOICES:
            self.dnd_key_cb.addItem(label, spec)
        self.dnd_key_cb.currentIndexChanged.connect(lambda _=0: self._on_hotkey("dnd", self.dnd_key_cb))
        dnd_row.addWidget(self.dnd_key_cb, 1)
        hb.addLayout(dnd_row)

        ph_row = QHBoxLayout()
        ph_row.setSpacing(6)
        ph_row.addWidget(make_label("仅藏桌宠", "sub"))
        self.pet_hide_key_cb = QComboBox()
        self.pet_hide_key_cb.setMinimumWidth(0)
        for spec, label in PET_HIDE_KEY_CHOICES:
            self.pet_hide_key_cb.addItem(label, spec)
        self.pet_hide_key_cb.currentIndexChanged.connect(lambda _=0: self._on_hotkey("pet_hide", self.pet_hide_key_cb))
        ph_row.addWidget(self.pet_hide_key_cb, 1)
        hb.addLayout(ph_row)

        th_row = QHBoxLayout()
        th_row.setSpacing(6)
        th_row.addWidget(make_label("切换主题", "sub"))
        self.theme_key_cb = QComboBox()
        self.theme_key_cb.setMinimumWidth(0)
        for spec, label in THEME_KEY_CHOICES:
            self.theme_key_cb.addItem(label, spec)
        self.theme_key_cb.currentIndexChanged.connect(lambda _=0: self._on_hotkey("theme", self.theme_key_cb))
        th_row.addWidget(self.theme_key_cb, 1)
        hb.addLayout(th_row)

        self.hotkey_status_label = make_label("共享屏幕或开会时按老板键可一键隐藏桌宠与顶部栏", "tiny", wrap=True)
        hb.addWidget(self.hotkey_status_label)
        lay.addWidget(hk_box)
        lay.addStretch(1)

    # ---- 分区 6：备份与更新 ----
    def _build_system_section(self):
        lay = self._add_section_page("system")

        upd_box, ub = make_box()
        ub.addWidget(make_label("⬆ 版本与自动更新", "h"))
        upd_row = QHBoxLayout()
        upd_row.setSpacing(6)
        mode_text = "便携版" if getattr(sys, "frozen", False) else "源码版"
        upd_row.addWidget(make_label(f"v{APP_VERSION} · {mode_text}", "chip"))
        upd_row.addStretch(1)
        self.update_btn = self._btn("⬆ 检查更新", lambda: self._call("check_updates"))
        upd_row.addWidget(self.update_btn)
        ub.addLayout(upd_row)
        self.update_status = make_label("每天静默检查，更新自动校验 SHA256 并保留数据与皮肤", "tiny", wrap=True)
        ub.addWidget(self.update_status)
        lay.addWidget(upd_box)

        bk_box, bb = make_box()
        bb.addWidget(make_label("📦 配置与皮肤一键备份", "h"))
        bb.addWidget(make_label("一键导出所有设置、统计数据与自定义皮肤为 .zip，换电脑可直接导入恢复。", "tiny", wrap=True))
        self.chk_backup_secrets = QCheckBox("导出包含密钥（默认脱敏）")
        self.chk_backup_secrets.setToolTip("勾选后备份包将包含同步密钥和凭据，请妥善保管")
        bb.addWidget(self.chk_backup_secrets)
        bk_row = QHBoxLayout()
        bk_row.setSpacing(6)
        bk_row.addWidget(self._btn("📦 导出备份", lambda: self._call("export_backup_interactive", self.chk_backup_secrets.isChecked())))
        bk_row.addWidget(self._btn("📥 导入恢复", lambda: self._call("import_backup_interactive")))
        bk_row.addStretch(1)
        bb.addLayout(bk_row)
        lay.addWidget(bk_box)

        sys_box, sb = make_box()
        sb.addWidget(make_label("🛠 系统与常用工具", "h"))
        self.chk_boot = self._chk("Windows 开机自动启动", lambda on: self._call("set_autostart", on))
        sb.addWidget(self.chk_boot)
        t_grid = QGridLayout()
        t_grid.setContentsMargins(0, 4, 0, 0)
        t_grid.setHorizontalSpacing(6)
        t_grid.setVerticalSpacing(6)
        self.self_check_btn = self._btn("🩺 一键体检", lambda: self._call("run_self_check_gui"))
        self.self_check_btn.setToolTip("检查素材、Claude Code 连接与本地端口状态")
        self.copy_diag_btn = self._btn("📋 复制诊断", lambda: self._call("copy_diagnostic_report"))
        self.copy_diag_btn.setToolTip("一键复制已脱敏的系统与平台状态诊断信息，方便反馈排障")
        tool_btns = (
            self.self_check_btn,
            self.copy_diag_btn,
            self._btn("⇄ 多设备同步", lambda: self._call("open_devices_page")),
            self._btn("👋 新手引导", lambda: self._call("show_welcome_dialog")),
            self._btn("📂 数据目录", lambda: self._call("open_data_dir")),
            self._btn("↻ 重启桌宠", lambda: self._call("restart_app")),
        )
        for idx, b in enumerate(tool_btns):
            t_grid.addWidget(b, idx // 2, idx % 2)
        sb.addLayout(t_grid)
        lay.addWidget(sys_box)
        lay.addStretch(1)

    def select_section(self, key):
        if key not in self._section_index:
            return
        self._current_section = key
        self.section_stack.setCurrentIndex(self._section_index[key])
        for k, b in self._pill_btns.items():
            b.setChecked(k == key)
        for k, b in self._side_btns.items():
            b.setChecked(k == key)
        self.content_scroll.verticalScrollBar().setValue(0)
        self.content_scroll.sync_width()

    def set_wide(self, wide):
        w = bool(wide)
        self._wide = w
        self.nav_side.setVisible(w)
        self.pill_wrap.setVisible(not w)
        self.mode_compact_btn.setChecked(not w)
        self.mode_wide_btn.setChecked(w)
        self.content_scroll.sync_width()

    def _set_panel_mode(self, mode):
        if callable(self._on_toggle_mode):
            self._on_toggle_mode(mode)
        self.refresh()

    def _open_providers_page(self):
        if callable(self._on_open_providers):
            self._on_open_providers()
            return
        panel = getattr(self.pet, "panel", None)
        if panel is not None and hasattr(panel, "show_providers"):
            panel.show_providers("")

    def _on_hotkey(self, kind, cb):
        spec = cb.currentData()
        if spec is None:
            return
        fn = getattr(self.pet, "set_hotkey", None)
        if callable(fn):
            fn(kind, str(spec))
        self.refresh()

    def _on_dialogue_pack(self, _idx=0):
        pid = self.dialogue_cb.currentData()
        if pid:
            self._call("set_dialogue_pack", str(pid))

    def _on_quiet_hours(self, _idx=0):
        sh = self.quiet_start_cb.currentData()
        eh = self.quiet_end_cb.currentData()
        if sh is not None and eh is not None:
            self._call("set_quiet_hours", None, int(sh), int(eh))

    def _btn(self, text, slot):
        b = QPushButton(text)
        b.setObjectName("smallBtn")
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(lambda _=False: slot())
        return b

    def _chk(self, text, slot):
        c = QCheckBox(text)
        c.toggled.connect(lambda on: slot(bool(on)))
        return c

    def _toggle_chk(self, text, attr, key):
        return self._chk(text, lambda on, a=attr, k=key: self._call("_toggle", a, k, on))

    def _call(self, name, *args):
        fn = getattr(self.pet, name, None)
        if callable(fn):
            fn(*args)
        self.refresh()

    def _on_claude_conn(self):
        if self._claude_connected:
            self._call("disconnect_claude_hooks")
        else:
            self._call("connect_claude_hooks")

    def _set_theme(self, mode):
        self._call("set_theme_mode", mode)

    def _on_glass_opacity(self, val):
        pct = int(val)
        t = get_theme()
        self.glass_opacity_lab.setText(f"{pct}%" if is_glass_theme(t) else f"{pct}%·玻璃")
        fn = getattr(self.pet, "set_glass_opacity", None)
        if callable(fn):
            fn(pct)
        else:
            set_glass_opacity(pct)
            win = self.window()
            if win is not None and hasattr(win, "apply_theme"):
                win.apply_theme(t)

    def _on_skin(self, _idx):
        sid = self.skin_cb.currentData()
        if sid:
            self._call("set_skin", str(sid))

    def _on_scale(self, _idx):
        val = self.scale_cb.currentData()
        if val is not None:
            self._call("set_scale", float(val))

    def _on_strip_auto_hide(self, on):
        strip = getattr(self.pet, "strip", None)
        if strip is not None:
            strip._toggle_auto_hide(on)

    def _on_strip_countdown(self, on):
        strip = getattr(self.pet, "strip", None)
        if strip is not None:
            strip._toggle_countdown(on)

    def _on_strip_today(self, on):
        strip = getattr(self.pet, "strip", None)
        if strip is not None and hasattr(strip, "_toggle_show_today"):
            strip._toggle_show_today(on)

    def _on_strip_sessions(self, on):
        strip = getattr(self.pet, "strip", None)
        if strip is not None and hasattr(strip, "_toggle_show_sessions"):
            strip._toggle_show_sessions(on)

    def _on_strip_style(self, style):
        strip = getattr(self.pet, "strip", None)
        if strip is not None and hasattr(strip, "set_style"):
            strip.set_style(style)
        self.refresh()

    def _on_strip_dock(self, dock):
        strip = getattr(self.pet, "strip", None)
        if strip is not None and hasattr(strip, "set_dock"):
            strip.set_dock(dock)
        self.refresh()

    def _on_strip_size(self, size):
        strip = getattr(self.pet, "strip", None)
        if strip is not None and hasattr(strip, "set_size"):
            strip.set_size(size)
        self.refresh()

    def _on_focus(self, _idx):
        mins = int(self.focus_cb.currentData() or 0)
        if mins <= 0:
            self._call("stop_focus")
        else:
            self._call("start_focus", mins)

    def _on_wait(self, _idx):
        val = self.wait_cb.currentData()
        if val is not None:
            self._call("set_approval_wait", int(val))

    def _on_clean(self, _idx):
        val = self.clean_cb.currentData()
        if val is not None:
            self._call("set_idle_cleanup", int(val))

    @staticmethod
    def _sync_chk(cb, checked):
        if cb.isChecked() != bool(checked):
            cb.blockSignals(True)
            cb.setChecked(bool(checked))
            cb.blockSignals(False)

    @staticmethod
    def _sync_combo(cb, value):
        idx = cb.findData(value)
        if idx >= 0 and cb.currentIndex() != idx:
            cb.blockSignals(True)
            cb.setCurrentIndex(idx)
            cb.blockSignals(False)

    def set_update_status(self, text, busy=False):
        self.update_status.setText(text)
        self.update_btn.setEnabled(not busy)

    def _refresh_claude_status(self):
        from . import install_hooks
        try:
            st = install_hooks.hooks_status()
        except Exception:
            st = {"installed": False, "path_matches": False}
        connected = bool(st.get("installed"))
        self._claude_connected = connected
        if connected and st.get("path_matches", True):
            self.claude_conn_label.setText("🟢 Claude Code 已连接")
            set_role(self.claude_conn_label, "good")
            self.claude_conn_btn.setText("断开")
        elif connected:
            self.claude_conn_label.setText("🟡 已连接（路径变动，建议重连）")
            set_role(self.claude_conn_label, "warn")
            self.claude_conn_btn.setText("重新连接")
            self._claude_connected = False
        else:
            self.claude_conn_label.setText("⚪ Claude Code 未连接")
            set_role(self.claude_conn_label, "sub")
            self.claude_conn_btn.setText("⚡ 一键连接")

    def refresh(self):
        pet = self.pet
        t = get_theme()
        self.theme_light.setChecked(t == "light")
        self.theme_dark.setChecked(t == "dark")
        self.theme_glass_dark.setChecked(t == "glass_dark")
        self.theme_glass_light.setChecked(t == "glass_light")
        op = get_glass_opacity()
        if self.glass_opacity_slider.value() != op:
            self.glass_opacity_slider.blockSignals(True)
            self.glass_opacity_slider.setValue(op)
            self.glass_opacity_slider.blockSignals(False)
        self.glass_opacity_lab.setText(f"{op}%" if is_glass_theme(t) else f"{op}%·玻璃")
        self.mode_compact_btn.setChecked(not self._wide)
        self.mode_wide_btn.setChecked(self._wide)

        scale = float(getattr(pet, "scale", 0.7))
        best_s = min((0.35, 0.5, 0.7, 0.9, 1.15), key=lambda s: abs(s - scale))
        self._sync_combo(self.scale_cb, best_s)
        self._sync_chk(self.chk_sharp, getattr(pet, "pixel_sharp", True))

        anim = getattr(pet, "anim", None)
        skins = anim.available_skins() if (anim and hasattr(anim, "available_skins")) else [
            {"id": "default", "label": "Hanaki", "count": 9}
        ]
        cur_skin = anim.active_skin_id() if (anim and hasattr(anim, "active_skin_id")) else "default"
        sig = [(s["id"], f"{s['label']}（{s['count']}）") for s in skins]
        existing = [(self.skin_cb.itemData(i), self.skin_cb.itemText(i)) for i in range(self.skin_cb.count())]
        if sig != existing:
            self.skin_cb.blockSignals(True)
            self.skin_cb.clear()
            for sid, label in sig:
                self.skin_cb.addItem(label, sid)
            self.skin_cb.blockSignals(False)
        self._sync_combo(self.skin_cb, cur_skin)
        self.del_skin_btn.setEnabled(str(cur_skin).startswith("skins/"))
        self.rename_skin_btn.setText("改名" if str(cur_skin).startswith("skins/") else "另存")
        self._refresh_skin_slots(anim, cur_skin)

        # 实时动作状态标签
        from .states import STATES as _STATES
        cur_st = str(getattr(pet, "state", "idle") or "idle")
        base_st = str(getattr(pet, "base_state", "idle") or "idle")
        cur_lb = _STATES.get(cur_st, {}).get("label", cur_st)
        base_lb = _STATES.get(base_st, {}).get("label", base_st)
        self.live_state_chip.setText(f"{cur_lb}" if cur_st == base_st else f"{cur_lb}（常驻：{base_lb}）")

        self._refresh_claude_status()

        self._sync_chk(self.chk_on_top, getattr(pet, "on_top", True))
        self._sync_chk(self.chk_bubble, getattr(pet, "bubble_on", True))
        self._sync_chk(self.chk_hud, getattr(pet, "hud_on", True))
        self._sync_chk(self.chk_walk_art, getattr(pet, "use_walk_art", True))
        self._sync_chk(self.chk_privacy, getattr(pet, "privacy", False))

        strip = getattr(pet, "strip", None)
        if strip is not None:
            self._sync_chk(self.chk_strip, strip.prefs.enabled)
            self._sync_chk(self.chk_strip_hide, strip.prefs.auto_hide)
            self._sync_chk(self.chk_strip_cd, strip.prefs.countdown)
            self._sync_chk(self.chk_strip_today, getattr(strip.prefs, "show_today", True))
            self._sync_chk(self.chk_strip_sess, getattr(strip.prefs, "show_sessions", True))
            st_style = getattr(strip.prefs, "style", "ring")
            st_dock = getattr(strip.prefs, "dock", "top")
            self.strip_ring_btn.setEnabled(st_style != "ring")
            self.strip_classic_btn.setEnabled(st_style != "classic")
            is_ring = st_style == "ring"
            self.strip_dock_top.setEnabled(is_ring and st_dock != "top")
            self.strip_dock_right.setEnabled(is_ring and st_dock != "right")
            self.strip_dock_left.setEnabled(is_ring and st_dock != "left")
            st_size = getattr(strip.prefs, "size", "sm")
            is_top_or_classic = (not is_ring) or (st_dock == "top")
            self.strip_size_sm.setEnabled(is_top_or_classic and st_size != "sm")
            self.strip_size_md.setEnabled(is_top_or_classic and st_size != "md")
            self.strip_size_lg.setEnabled(is_top_or_classic and st_size != "lg")
        self._refresh_strip_order(strip)

        self._sync_chk(self.chk_wander, getattr(pet, "wander_on", True))
        self._sync_chk(self.chk_follow, getattr(pet, "follow_on", False))
        self._sync_chk(self.chk_physics, getattr(pet, "physics_on", True))
        self._sync_chk(self.chk_qalert, getattr(pet, "quota_alerts_on", True))
        self._sync_chk(self.chk_ambient, getattr(pet, "ambient_on", True))
        self._sync_chk(self.chk_sit, getattr(pet, "sit_reminder_on", True))
        self._sync_chk(self.chk_sound, getattr(pet, "sound_on", False))
        self._sync_chk(self.chk_dnd, getattr(pet, "dnd", False))
        self._sync_chk(self.chk_quiet_hours, getattr(pet, "quiet_hours_on", False))
        self._sync_combo(self.quiet_start_cb, int(getattr(pet, "quiet_start_hour", 23)) % 24)
        self._sync_combo(self.quiet_end_cb, int(getattr(pet, "quiet_end_hour", 8)) % 24)
        self._sync_combo(self.dialogue_cb, str(getattr(pet, "dialogue_pack", "default") or "default"))
        import os as _os
        sd = str(getattr(pet, "sound_done_path", "") or "")
        sw = str(getattr(pet, "sound_waiting_path", "") or "")
        self.sound_done_lab.setText(clip(_os.path.basename(sd), 16) if sd else "系统默认")
        self.sound_wait_lab.setText(clip(_os.path.basename(sw), 16) if sw else "系统默认")

        # 快捷键状态同步
        self._sync_combo(self.boss_key_cb, str(getattr(pet, "boss_key", "") or ""))
        self._sync_combo(self.dnd_key_cb, str(getattr(pet, "dnd_key", "") or ""))
        self._sync_combo(self.pet_hide_key_cb, str(getattr(pet, "pet_hide_key", "") or ""))
        self._sync_combo(self.theme_key_cb, str(getattr(pet, "theme_key", "") or ""))
        hk_fn = getattr(pet, "hotkey_status", None)
        if callable(hk_fn):
            notes = []
            for label, kind in (("老板键", "boss"), ("勿扰键", "dnd"), ("仅藏桌宠", "pet_hide"), ("切主题", "theme")):
                info = hk_fn(kind)
                if not info.get("spec"):
                    continue
                if info.get("ok"):
                    notes.append(f"🟢 {label} {info['spec']} 已生效")
                elif info.get("error"):
                    notes.append(f"⚠ {label} {info['spec']}：{info['error']}")
            if notes:
                self.hotkey_status_label.setText(" · ".join(notes))
            else:
                self.hotkey_status_label.setText("快捷键当前已关闭；下拉选择组合键即可立即生效")

        focus_on = bool(getattr(pet, "focus_on", False))
        self._sync_combo(self.focus_cb, int(getattr(pet, "focus_minutes", 25)) if focus_on else 0)
        left_fn = getattr(pet, "focus_left_text", None)
        self.focus_status.setText(left_fn().strip("（）") if (focus_on and callable(left_fn)) else "")

        self._sync_chk(self.chk_codex, getattr(pet, "codex_on", True))
        self._sync_chk(self.chk_approvals, getattr(pet, "approvals_on", True))
        aw_fn = getattr(pet, "autowake_enabled", None)
        self._sync_chk(self.chk_autowake, aw_fn() if callable(aw_fn) else True)
        self._sync_chk(self.chk_fetch, getattr(pet, "fetch_quota_on", True))
        self._sync_chk(self.chk_cli_fb, getattr(pet, "cli_fallback_on", True))
        sync_running = bool(getattr(pet, "sync", None) and pet.sync.running)
        self._sync_chk(self.chk_sync, sync_running)
        self.sync_info_btn.setEnabled(sync_running)
        self.sync_rot_btn.setEnabled(sync_running)
        self._sync_combo(self.wait_cb, int(getattr(pet, "approval_wait", 120)))
        self._sync_combo(self.clean_cb, int(getattr(pet, "idle_cleanup_min", 30)))

        boot_fn = getattr(pet, "autostart_enabled", None)
        self._sync_chk(self.chk_boot, boot_fn() if callable(boot_fn) else False)

        avail = getattr(pet, "_available_update", None)
        if avail and avail.get("has_update"):
            tag = avail.get("tag") or f"v{avail.get('latest', '')}"
            self.update_btn.setText(f"⬆ 更新 {tag}")
            if self.update_btn.objectName() != "primary":
                self.update_btn.setObjectName("primary")
                self.update_btn.style().unpolish(self.update_btn)
                self.update_btn.style().polish(self.update_btn)
        else:
            self.update_btn.setText("⬆ 检查更新")
            if self.update_btn.objectName() != "smallBtn":
                self.update_btn.setObjectName("smallBtn")
                self.update_btn.style().unpolish(self.update_btn)
                self.update_btn.style().polish(self.update_btn)

        upd_msg = getattr(pet, "_update_status_text", "")
        upd_busy = bool(getattr(pet, "_updater", None) and pet._updater.is_busy())
        if upd_msg:
            self.set_update_status(upd_msg, busy=upd_busy)

    def _refresh_strip_order(self, strip):
        """渲染顶部余额栏的可视化排序与显隐列表（↑/↓ 立即重排顶部栏）。"""
        if strip is None or not hasattr(strip, "ordered_active_providers"):
            self.strip_order_wrap.hide()
            self.strip_off_note.show()
            return
        items = strip.ordered_active_providers()
        show_box = bool(strip.prefs.enabled and items)
        self.strip_order_wrap.setVisible(show_box)
        self.strip_off_note.setVisible(not show_box)
        if not show_box:
            return
        sig = tuple((pid, getattr(p, "icon", "◈"), getattr(p, "name", pid), vis) for pid, p, vis in items)
        if sig == self._strip_order_sig:
            return
        self._strip_order_sig = sig
        clear_layout(self.strip_order_lay)
        n = len(items)
        for idx, (pid, p, vis) in enumerate(items):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            short = (getattr(p, "name", "") or pid).replace(" (AG)", "").strip()
            cb = QCheckBox(f"{getattr(p, 'icon', '◈')} {clip(short, 16)}")
            cb.setChecked(bool(vis))
            cb.setMinimumWidth(0)
            cb.toggled.connect(lambda on, k=pid, s=strip: (s._toggle_provider(k, bool(on)), self.refresh()))
            row.addWidget(cb, 1)

            up = QPushButton("↑")
            up.setObjectName("smallBtn")
            up.setFixedWidth(28)
            up.setCursor(Qt.PointingHandCursor)
            up.setToolTip("在顶部余额栏中向左移")
            up.setEnabled(idx > 0)
            up.clicked.connect(lambda _=False, k=pid, s=strip: (s.move_provider(k, -1), self.refresh()))
            row.addWidget(up)

            dn = QPushButton("↓")
            dn.setObjectName("smallBtn")
            dn.setFixedWidth(28)
            dn.setCursor(Qt.PointingHandCursor)
            dn.setToolTip("在顶部余额栏中向右移")
            dn.setEnabled(idx < n - 1)
            dn.clicked.connect(lambda _=False, k=pid, s=strip: (s.move_provider(k, 1), self.refresh()))
            row.addWidget(dn)

            self.strip_order_lay.addLayout(row)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            fn = getattr(self.pet, "import_dropped_path", None)
            if callable(fn):
                for url in event.mimeData().urls():
                    if url.isLocalFile():
                        fn(url.toLocalFile())
                        self.refresh()
                        event.acceptProposedAction()
                        return
        super().dropEvent(event)

    def _refresh_skin_slots(self, anim, cur_skin):
        """把当前皮肤的 9 个动作缩略图画到 3×3 按钮上（按文件 mtime 缓存，无多余磁盘 IO）。"""
        if not anim or not hasattr(anim, "resolve_path"):
            return
        import os
        sharp = bool(getattr(self.pet, "pixel_sharp", True))
        paths = {}
        mtimes = []
        for fname in self.skin_slot_btns:
            p = anim.resolve_path(fname)
            paths[fname] = p
            try:
                mt = os.path.getmtime(p) if p else 0
            except OSError:
                mt = 0
            mtimes.append((fname, p, mt))
        sig = (cur_skin, sharp, tuple(mtimes))
        if sig == self._slot_sig:
            return
        self._slot_sig = sig
        mode = Qt.FastTransformation if sharp else Qt.SmoothTransformation
        for fname, btn in self.skin_slot_btns.items():
            p = paths.get(fname)
            if not p:
                btn.setIcon(QIcon())
                continue
            pix = QPixmap(p)
            if not pix.isNull():
                thumb = pix.scaled(40, 40, Qt.KeepAspectRatio, mode)
                btn.setIcon(QIcon(thumb))


class UsagePanel(QWidget):
    def __init__(self, hub, pet):
        super().__init__(None)
        self.hub = hub
        self.pet = pet
        self._bound_providers = []
        self._moved_manually = False
        self._provider_pid = ""          # 外部来源单页模式下当前选中的 pid
        self._bar_sig = None
        self.provider_buttons = {}       # key -> QPushButton
        self._scroll_areas = []
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("Claude Pet 用量面板")
        self.setStyleSheet(panel_qss())
        self.setMinimumSize(360, 480)
        self.info = SysInfo(cpu_fallback=lambda: getattr(pet.ambient, "cpu_percent", None))
        self.provider = str(pet.settings.value('panel_provider', 'claude'))
        if self.provider not in ('claude', 'codex'):
            self.provider = 'claude'
        self.sections = {p: str(pet.settings.value('panel_section_' + p, 'quota')) for p in ('claude', 'codex')}
        self.section = 'quota'

        outer = QVBoxLayout(self)
        if is_glass_theme():
            outer.setContentsMargins(0, 0, 0, 0)
        else:
            outer.setContentsMargins(14, 14, 14, 14)
        self._outer_lay = outer
        card = QFrame()
        card.setObjectName("card")
        outer.addWidget(card)
        self.card = card          # 阴影在 paintEvent 里自己画：阴影特效套在滚动区外面会把背景画成黑的
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 12, 10, 12)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(2)
        self.brand = make_label("🐾 Pet", "title")
        top.addWidget(self.brand)
        self.plan = make_label("", "chip")
        self.plan.hide()
        top.addWidget(self.plan)
        top.addStretch(1)

        def _nav_icon(glyph, tip, slot):
            b = QPushButton(glyph)
            b.setObjectName("iconTab")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False: slot())
            return b

        def _nav_chip(label, tip, slot):
            b = QPushButton(label)
            b.setObjectName("navChip")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False: slot())
            return b

        self.settings_button = _nav_icon("⚙", "设置与更新", self.show_settings)
        top.addWidget(self.settings_button)
        self.theme_button = self._icon_button(self._theme_glyph(get_theme()), "切换主题风格（浅粉 / 暗夜 / 玻璃深 / 玻璃浅）", self._toggle_theme)
        top.addWidget(self.theme_button)
        self.mode_button = self._icon_button("大窗", "切换大窗口 / 小卡片", self.toggle_panel_mode)
        top.addWidget(self.mode_button)
        top.addWidget(self._icon_button("↻", "刷新", self._refresh_now))
        top.addWidget(self._icon_button("×", "关闭（Esc）", self.hide))
        lay.addLayout(top)

        # ---- 清晰的文字导航栏（替代难以辨认的纯符号图标） ----
        nav_row = QHBoxLayout()
        nav_row.setContentsMargins(0, 0, 0, 0)
        nav_row.setSpacing(4)
        self.overview_button = _nav_chip("总览", "全部 AI 额度与余额总览", self.show_overview)
        self.dashboard_button = _nav_chip("统计", "跨平台统一用量统计看板", self.show_dashboard)
        self.system_button = _nav_chip("电脑", "CPU / 内存 / 显卡实时状态", self.show_system)
        self.devices_button = _nav_chip("同步", "多设备局域网用量同步", self.show_devices)
        for nb in (self.overview_button, self.dashboard_button, self.system_button, self.devices_button):
            nav_row.addWidget(nb, 1)
        lay.addLayout(nav_row)

        # ---- 统一来源图标栏：每个已开启的 AI 来源平级占一个标签，点「＋ 平台」进统一总开关 ----
        self.provider_bar_lay = QHBoxLayout()
        self.provider_bar_lay.setContentsMargins(0, 0, 0, 0)
        self.provider_bar_lay.setSpacing(4)
        self.providers = QButtonGroup(self)
        self.providers.setExclusive(True)
        lay.addLayout(self.provider_bar_lay)

        self.tabs_bar = QWidget()
        self.tabs_bar.setAutoFillBackground(False)
        tabs = QHBoxLayout(self.tabs_bar)
        tabs.setContentsMargins(0, 0, 0, 0)
        tabs.setSpacing(4)
        self.tabs = QButtonGroup(self)
        for i, text in enumerate(("额度", "会话", "统计")):
            btn = QPushButton(text)
            btn.setObjectName("tab")
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            btn.setCursor(Qt.PointingHandCursor)
            self.tabs.addButton(btn, i)
            tabs.addWidget(btn, 1)
        self.tabs.idClicked.connect(self._switch)
        lay.addWidget(self.tabs_bar)

        self.extra_header = make_label("", "h")
        self.extra_header.hide()
        lay.addWidget(self.extra_header)

        self.stack = QStackedWidget()
        self.page_keys = [('claude', 'quota'), ('claude', 'sessions'), ('claude', 'stats'),
                          ('codex', 'quota'), ('codex', 'sessions'), ('codex', 'stats'), ('system', 'system'),
                          ('devices', 'devices'), ('providers', 'providers'), ('settings', 'settings'),
                          ('overview', 'overview'), ('dashboard', 'dashboard')]
        self.settings_page = SettingsPage(
            pet, on_toggle_mode=self.set_panel_mode, on_open_providers=lambda: self.show_providers("")
        )
        self.devices_page = DevicesPage(hub, pet)
        self.overview_page = OverviewPage(
            pet, self.open_provider_from_overview,
            on_manage=lambda: self.show_providers(""),
            on_dashboard=self.show_dashboard,
        )
        self.dashboard_page = UnifiedStatsPage(hub, pet)
        self.providers_page = ProvidersPage(pet, on_focus_lost=lambda: self.show_providers(""))
        self.pages = [QuotaPage(hub, pet), SessionsPage(pet, 'claude'), StatsPage(hub, pet),
                      CodexPage(pet), SessionsPage(pet, 'codex'), CodexStatsPage(pet.codex, pet), SystemPage(self.info),
                      self.devices_page, self.providers_page, self.settings_page, self.overview_page,
                      self.dashboard_page]
        for page in self.pages:
            if page is self.settings_page:
                # SettingsPage 自带左侧固定导航/顶部胶囊 + 右侧独立滚动区，直接放进 stack 避免双层滚动条
                page.setAutoFillBackground(False)
                self._scroll_areas.append(page.content_scroll)
                self.stack.addWidget(page)
                continue
            scroll = _FitScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.viewport().setAutoFillBackground(False)
            page.setAutoFillBackground(False)
            holder = QWidget()
            holder.setObjectName("holder")
            holder.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            hl = QVBoxLayout(holder)
            hl.setContentsMargins(0, 0, 6, 0)
            hl.addWidget(page)
            scroll.setWidget(holder)
            # setWidget 会强制给内容涂底色，透明窗口里就成了一块黑，这里关掉
            holder.setAutoFillBackground(False)
            scroll.viewport().setAutoFillBackground(False)
            scroll.viewport().setStyleSheet("QWidget#qt_scrollarea_viewport { background: transparent; }")
            self._scroll_areas.append(scroll)
            self.stack.addWidget(scroll)
        lay.addWidget(self.stack, 1)

        # Windows 上 Qt.Tool 无边框窗口从浏览器切回时，点子输入框可能不自动激活键盘焦点：显式激活窗口
        for cls in (QLineEdit, QPlainTextEdit, QDoubleSpinBox):
            for inp in self.findChildren(cls):
                inp.installEventFilter(self)

        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        foot.setSpacing(4)
        self.status = make_label("", "tiny", wrap=True)
        foot.addWidget(self.status, 1)
        grip = QSizeGrip(card)
        grip.setFixedSize(14, 14)
        grip.setToolTip("拖动调整面板大小")
        foot.addWidget(grip, 0, Qt.AlignRight | Qt.AlignBottom)
        lay.addLayout(foot)

        self._switching_mode = False
        saved_mode = str(pet.settings.value("panel_mode", "compact") or "compact")
        self.panel_mode = "wide" if saved_mode == "wide" else "compact"
        self._apply_mode_size(reposition=False)
        self._drag = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        hub.quota_changed.connect(self._on_data)
        hub.local_changed.connect(self._on_data)
        hub.remote_changed.connect(self._on_data)
        pet.codex.quota_changed.connect(self._on_data)
        pet.codex.status_changed.connect(self._on_data)
        pet.codex.stats_changed.connect(self._on_data)
        self.bind_providers()
        self.select_provider(self.provider)
        avail = getattr(pet, "_available_update", None)
        if avail and avail.get("has_update"):
            self.set_update_badge(True, avail.get("tag") or f"v{avail.get('latest', '')}")

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress and not self.isActiveWindow():
            self.activateWindow()
            self.raise_()
        return super().eventFilter(obj, event)

    def _screen_area(self):
        screen = QGuiApplication.screenAt(self.frameGeometry().center()) or QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 800)

    def _wide_bounds(self, area):
        max_w = max(780, min(1600, area.width() - 40))
        max_h = max(560, min(900, area.height() - 40))
        def_w = max(780, min(1120, int(area.width() * 0.80), max_w))
        def_h = max(560, min(720, int(area.height() * 0.82), max_h))
        return def_w, def_h, max_w, max_h

    def _apply_mode_size(self, reposition=False):
        area = self._screen_area()
        self._switching_mode = True
        try:
            if self.panel_mode == "wide":
                def_w, def_h, max_w, max_h = self._wide_bounds(area)
                w = int(self.pet.settings.value("panel_wide_w", def_w) or def_w)
                h = int(self.pet.settings.value("panel_wide_h", def_h) or def_h)
                w = max(780, min(w, max_w))
                h = max(560, min(h, max_h))
                self.resize(w, h)
                self.mode_button.setText("小窗")
                self.mode_button.setToolTip("切回小卡片模式")
                if reposition:
                    sx = self.pet.settings.value("panel_wide_x", None)
                    sy = self.pet.settings.value("panel_wide_y", None)
                    placed = False
                    if sx is not None and sy is not None:
                        try:
                            px, py = int(sx), int(sy)
                            if QGuiApplication.screenAt(QPoint(px + 40, py + 40)) is not None:
                                px = max(area.left(), min(px, area.right() - w))
                                py = max(area.top(), min(py, area.bottom() - h))
                                self.move(px, py)
                                placed = True
                        except (TypeError, ValueError):
                            pass
                    if not placed:
                        cx = area.left() + max(0, (area.width() - w) // 2)
                        cy = area.top() + max(0, (area.height() - h) // 2)
                        self.move(int(cx), int(cy))
            else:
                pw = max(360, min(640, int(self.pet.settings.value("panel_w", 412) or 412)))
                ph = max(480, min(area.height() - 20, int(self.pet.settings.value("panel_h", 640) or 640)))
                self.resize(pw, ph)
                self.mode_button.setText("大窗")
                self.mode_button.setToolTip("切换大窗口（宽屏设置与总览）")
                if reposition:
                    sx = self.pet.settings.value("panel_x", None)
                    sy = self.pet.settings.value("panel_y", None)
                    if sx is not None and sy is not None:
                        try:
                            px, py = int(sx), int(sy)
                            if QGuiApplication.screenAt(QPoint(px + 40, py + 40)) is not None:
                                self.move(max(area.left(), min(px, area.right() - pw)),
                                          max(area.top(), min(py, area.bottom() - ph)))
                        except (TypeError, ValueError):
                            pass
        finally:
            self._switching_mode = False
        self._sync_responsive()

    def _sync_responsive(self):
        wide = self.width() >= 640
        for page in getattr(self, "pages", ()):
            fn = getattr(page, "set_wide", None)
            if callable(fn):
                fn(wide)
        if hasattr(self, "settings_page"):
            self.settings_page.set_wide(wide)
        if hasattr(self, "overview_page"):
            self.overview_page.set_wide(wide)
        if hasattr(self, "dashboard_page"):
            self.dashboard_page.set_wide(wide)
        if hasattr(self, "provider_bar_lay"):
            self._rebuild_provider_bar()
        self._sync_scroll_widths()

    def set_panel_mode(self, mode):
        target = "wide" if str(mode) == "wide" else "compact"
        if target == self.panel_mode:
            return
        self.panel_mode = target
        self.pet.settings.setValue("panel_mode", target)
        self._apply_mode_size(reposition=True)
        self.refresh()
        QTimer.singleShot(0, self._sync_scroll_widths)

    def toggle_panel_mode(self):
        self.set_panel_mode("compact" if self.panel_mode == "wide" else "wide")

    def _sync_scroll_widths(self):
        for sc in self._scroll_areas:
            sc.sync_width()

    def set_update_badge(self, has_update, tag=""):
        self.settings_button.setText("⚙•" if has_update else "⚙")
        self.settings_button.setToolTip(
            f"发现新版本 {tag} · 点击查看并更新" if (has_update and tag) else "设置与更新"
        )
        self.settings_button.setProperty("hasUpdate", bool(has_update))
        self.settings_button.style().unpolish(self.settings_button)
        self.settings_button.style().polish(self.settings_button)

    @staticmethod
    def _theme_glyph(theme):
        return {"light": "☀", "dark": "☾", "glass_dark": "◈", "glass_light": "◇"}.get(theme, "☾")

    def _sync_win_glass(self):
        t = get_theme()
        glass = is_glass_theme(t)
        if getattr(self, "_outer_lay", None) is not None:
            if glass:
                self._outer_lay.setContentsMargins(0, 0, 0, 0)
            else:
                self._outer_lay.setContentsMargins(14, 14, 14, 14)
        if not self.isVisible():
            return
        try:
            if glass:
                dpr = self.devicePixelRatioF() or 1.0
                rect = (0, 0, int(self.width() * dpr), int(self.height() * dpr))
                winutil.apply_glass_effect(int(self.winId()), t, rect=rect, radius=int(8 * dpr))
            else:
                winutil.apply_glass_effect(int(self.winId()), "none")
        except Exception:
            pass

    def apply_theme(self, theme=None):
        t = theme or get_theme()
        if getattr(self, "_outer_lay", None) is not None:
            if is_glass_theme(t):
                self._outer_lay.setContentsMargins(0, 0, 0, 0)
            else:
                self._outer_lay.setContentsMargins(14, 14, 14, 14)
        self.setStyleSheet(panel_qss(t))
        self.theme_button.setText(self._theme_glyph(t))
        self.theme_button.setToolTip(f"当前：{THEME_LABELS.get(t, t)} · 点击切换风格")
        # 主题切换时刷新单色官方图标（OpenAI / Copilot / Cursor / Kimi 在深色下用反白版、浅色下用深黑版）
        from . import brand_icons
        self._bar_sig = None
        self._rebuild_provider_bar()
        if hasattr(self, "providers_page"):
            pp = self.providers_page
            pp.codex_on.setIcon(brand_icons.brand_qicon("codex", 15))
            pp.ag_on.setIcon(brand_icons.brand_qicon("gemini", 15))
            pp.ds_on.setIcon(brand_icons.brand_qicon("deepseek", 15))
            pp.cp_on.setIcon(brand_icons.brand_qicon("copilot", 15))
            pp.cp_box.toggle_btn.setIcon(brand_icons.brand_qicon("copilot", 14))
            pp._sig = None
            pp._custom_list_sig = None
            if self.section == "providers":
                pp.refresh()
        if hasattr(self, "overview_page"):
            self.overview_page._sig = None
            if self.section == "overview":
                self.overview_page.refresh()
        if hasattr(self, "settings_page"):
            self.settings_page.refresh()
        if hasattr(self, "dashboard_page"):
            self.dashboard_page._sig = None
            if self.section == "dashboard":
                self.dashboard_page.refresh()
        self._sync_scroll_widths()
        QTimer.singleShot(0, self._sync_scroll_widths)
        self._sync_win_glass()
        QTimer.singleShot(0, self._sync_win_glass)
        self.update()

    def _toggle_theme(self):
        nxt = next_theme(get_theme())
        if hasattr(self.pet, "set_theme_mode"):
            self.pet.set_theme_mode(nxt)
        else:
            self.apply_theme(nxt)

    def _provider_bar_entries(self):
        entries = [("claude", "claude", "✳", "Claude", "Claude 额度 / 会话 / 统计")]
        if bool(getattr(self.pet, "codex_on", True)):
            entries.append(("codex", "codex", "◎", "Codex", "Codex 额度 / 会话 / 统计"))
        for p in getattr(self.pet, "providers", {}).values():
            if p.kind in ("claude", "codex"):
                continue
            raw_name = (getattr(p, "name", "") or p.pid).replace(" (AG)", "").strip()
            entries.append((p.pid, p.kind, getattr(p, "icon", "◈"), raw_name, f"{p.name}（点击查看与设置）"))
        return entries

    def _rebuild_provider_bar(self):
        entries = self._provider_bar_entries()
        wide = self.width() >= 680
        sig = (wide, tuple((k, kind, icon, label) for k, kind, icon, label, _ in entries))
        if sig == self._bar_sig:
            self._sync_provider_bar_checked()
            return
        self._bar_sig = sig
        for b in list(self.providers.buttons()):
            self.providers.removeButton(b)
        clear_layout(self.provider_bar_lay)
        self.provider_buttons = {}

        from . import brand_icons
        n = len(entries)
        for key, kind, icon, label, tip in entries:
            if wide:
                text = clip(label, 12)
            elif n <= 3:
                text = clip(label, 8)
            elif n <= 6:
                short_map = {"DeepSeek": "DS", "OpenRouter": "OR", "Copilot": "CP"}
                text = short_map.get(label, clip(label, 6))
            else:
                text = ""
            b = QPushButton(text)
            b.setObjectName("providerTab")
            b.setProperty("kind", kind)
            b.setIcon(brand_icons.brand_qicon(kind, 15, name=label))
            b.setIconSize(QSize(14, 14))
            b.setCheckable(True)
            b.setMinimumWidth(0)
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            if key in ("claude", "codex"):
                b.clicked.connect(lambda _=False, k=key: self.select_provider(k))
            else:
                b.clicked.connect(lambda _=False, k=key: self.show_providers(k))
            self.providers.addButton(b)
            self.provider_bar_lay.addWidget(b, 1)
            self.provider_buttons[key] = b

        plus = QPushButton("＋ 平台" if (wide or n <= 3) else "＋")
        plus.setObjectName("providerTab")
        plus.setProperty("kind", "manage")
        plus.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        plus.setCheckable(True)
        plus.setToolTip("AI 平台总开关、密钥配置与自定义接口")
        plus.setCursor(Qt.PointingHandCursor)
        plus.clicked.connect(lambda _=False: self.show_providers(""))
        self.providers.addButton(plus)
        self.provider_bar_lay.addWidget(plus, 0)
        self.provider_buttons["__manage__"] = plus
        self._sync_provider_bar_checked()

    def _sync_provider_bar_checked(self):
        target = None
        if self.section in ("quota", "sessions", "stats"):
            target = self.provider
        elif self.section == "providers":
            target = self._provider_pid if self._provider_pid in self.provider_buttons else "__manage__"
        self.providers.setExclusive(False)
        for key, b in self.provider_buttons.items():
            b.setChecked(key == target)
        self.providers.setExclusive(True)

    def bind_providers(self):
        for p in self._bound_providers:
            try:
                p.changed.disconnect(self._on_data)
            except (RuntimeError, TypeError):
                pass
        self._bound_providers = []
        for p in getattr(self.pet, "providers", {}).values():
            if p.kind in ("claude", "codex"):
                continue
            try:
                p.changed.connect(self._on_data)
                self._bound_providers.append(p)
            except Exception:
                pass
        self._rebuild_provider_bar()

    def _icon_button(self, text, tip, slot):
        btn = QPushButton(text)
        btn.setObjectName("icon")
        btn.setToolTip(tip)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda _=False: slot())
        return btn

    def _refresh_now(self):
        if self.section == "settings":
            self.settings_page.refresh()
            self.status.setText("设置已同步")
            return
        if self.section == "dashboard":
            self.dashboard_page._sig = None
            self.dashboard_page.refresh()
            self.status.setText("统计已刷新")
            return
        if self.section == "overview":
            for p in getattr(self.pet, "providers", {}).values():
                try:
                    p.refresh(force=True)
                except Exception:
                    pass
            self.overview_page._sig = None
            self.overview_page.refresh()
            self.status.setText("正在刷新全部 AI 额度…")
            return
        if self.section == "providers":
            if self._provider_pid and self._provider_pid in getattr(self.pet, "providers", {}):
                self.pet.providers[self._provider_pid].refresh(force=True)
                self.status.setText("正在刷新…")
                return
            count = 0
            for p in getattr(self.pet, "providers", {}).values():
                if p.kind not in ("claude", "codex"):
                    p.refresh(force=True)
                    count += 1
            self.status.setText(f"正在刷新 {count} 个来源…" if count else "暂无其它来源")
            return
        (self.pet.codex if self.provider == 'codex' else self.hub).refresh_quota(force=True)
        self.status.setText("正在刷新…")

    def _switch(self, idx):
        self.navigate(self.provider, ('quota', 'sessions', 'stats')[idx])

    def select_provider(self, provider):
        if provider == 'codex' and not bool(getattr(self.pet, "codex_on", True)):
            provider = 'claude'
        section = self.sections.get(provider, 'quota')
        self.navigate(provider, section if section in ('quota', 'sessions', 'stats') else 'quota')

    def navigate(self, provider, section):
        if (provider, section) not in self.page_keys:
            return
        self.provider, self.section = provider, section
        self._provider_pid = ""
        self.sections[provider] = section
        self.pet.settings.setValue('panel_provider', provider)
        self.pet.settings.setValue('panel_section_' + provider, section)
        self._rebuild_provider_bar()
        self.tabs.button(('quota', 'sessions', 'stats').index(section)).setChecked(True)
        self.tabs_bar.show()
        self.extra_header.hide()
        self.overview_button.setChecked(False)
        self.dashboard_button.setChecked(False)
        self.system_button.setChecked(False)
        self.devices_button.setChecked(False)
        self.settings_button.setChecked(False)
        self.stack.setCurrentIndex(self.page_keys.index((provider, section)))
        self.info.set_active(False)
        self.refresh()

    _EXTRA_TITLES = {
        "overview": "全部 AI 额度总览",
        "dashboard": "跨平台统一统计",
        "system": "电脑硬件状态",
        "devices": "多设备同步",
        "providers": "AI 平台总开关与接口管理",
        "settings": "设置与更新",
    }

    def _show_extra(self, key, show_title=True):
        self.section = key
        self._rebuild_provider_bar()
        self.tabs.setExclusive(False)
        for b in self.tabs.buttons():
            b.setChecked(False)
        self.tabs.setExclusive(True)
        self.tabs_bar.hide()
        if show_title:
            self.extra_header.setText(self._EXTRA_TITLES.get(key, ""))
            self.extra_header.show()
        else:
            self.extra_header.hide()
        self.stack.setCurrentIndex(self.page_keys.index((key, key)))
        self.overview_button.setChecked(key == 'overview')
        self.dashboard_button.setChecked(key == 'dashboard')
        self.system_button.setChecked(key == 'system')
        self.devices_button.setChecked(key == 'devices')
        self.settings_button.setChecked(key == 'settings')
        self.info.set_active(self.isVisible() and key == 'system')
        self.refresh()
        QTimer.singleShot(0, self._sync_scroll_widths)

    def show_overview(self):
        self._provider_pid = ""
        self.overview_page._sig = None
        self._show_extra('overview')

    def show_dashboard(self):
        self._provider_pid = ""
        self.dashboard_page._sig = None
        self._show_extra('dashboard')

    def open_provider_from_overview(self, pid, panel_kind):
        if panel_kind in ("claude", "codex"):
            self.navigate(panel_kind, "quota")
        else:
            self.show_providers(pid)

    def show_system(self):
        self._provider_pid = ""
        self._show_extra('system')

    def show_devices(self):
        self._provider_pid = ""
        self._show_extra('devices')

    def show_providers(self, pid=""):
        self._provider_pid = pid or ""
        page = self.pages[self.page_keys.index(('providers', 'providers'))]
        page.focus(self._provider_pid)
        # 管理页首卡已有「AI 平台总开关」标题，单来源页顶部来源栏已高亮，均无需重复标题
        self._show_extra('providers', show_title=False)

    def show_settings(self):
        self._provider_pid = ""
        self._show_extra('settings')

    def show_tab(self, idx):
        # 保留老版本命令行里 pet.bat panel <数字> 的页码，也支持字符串名（如 'settings' / 'overview' / 'dashboard'）。
        routes = {0: ('claude', 'quota'), 1: ('claude', 'stats'), 2: ('claude', 'sessions'),
                  4: ('codex', 'quota'), 5: ('codex', 'sessions'), 6: ('codex', 'stats')}
        if idx in (3, 'system'):
            self.show_system()
        elif idx in (7, 'devices'):
            self.show_devices()
        elif idx in (8, 'providers'):
            self.show_providers()
        elif idx in (9, 'settings'):
            self.show_settings()
        elif idx in (10, 'overview'):
            self.show_overview()
        elif idx in (11, 'dashboard', 'all_stats'):
            self.show_dashboard()
        elif idx in routes:
            self.navigate(*routes[idx])

    def _on_data(self):
        if self.isVisible():
            self.refresh()

    def refresh(self):
        if not self.isVisible():
            return
        codex_on = bool(getattr(self.pet, "codex_on", True))
        self._rebuild_provider_bar()
        if not codex_on and self.provider == 'codex' and self.section in ('quota', 'sessions', 'stats'):
            self.navigate('claude', self.section)
            return
        q = (self.pet.codex.quota if self.provider == 'codex' else self.hub.quota) or {}
        plan = str(q.get("plan") or "").strip()
        self.plan.setText(plan.capitalize())
        self.plan.setVisible(bool(plan) and self.section not in ('overview', 'dashboard', 'system', 'devices', 'providers', 'settings'))
        self.pages[self.stack.currentIndex()].refresh()
        self.status.setText(self._status_text())

    def _status_text(self):
        if self.section == 'overview':
            return '全平台额度与余额总览'
        if self.section == 'dashboard':
            return '全平台额度与用量整合 · Claude / Codex / Gemini / DeepSeek / 自定义'
        if self.section=='system':
            return '实时硬件监控'
        if self.section=='devices':
            return '局域网 / Tailscale 同步'
        if self.section=='providers':
            return '密钥仅存本机'
        if self.section=='settings':
            return f'v{APP_VERSION} · 改动即时生效'
        if self.provider == 'codex':
            local=self.pet.codex.local or {}
            return self.pet.codex.error or (self.pet.codex.quota_status() +
                                           ' · 统计 ' + fmt_ago(local.get('at')))
        bits = []
        q = self.hub.quota
        if q:
            src = str(self.hub.source_text() or "Anthropic").split("（")[0].strip()
            bits.append(f"{src} · {fmt_ago(q.get('fetched_at'))}")
        if self.hub.quota_error:
            bits.append(f"{self.hub.error_short()}：{self.hub.quota_error}")
        loc = self.hub.local or {}
        if loc.get("ready"):
            bits.append(f"记录 {fmt_ago(loc.get('at'))}")
        return " · ".join(bits)

    def show_near(self, rect):
        is_wide = self.panel_mode == "wide"
        xk, yk = ("panel_wide_x", "panel_wide_y") if is_wide else ("panel_x", "panel_y")
        saved_x = self.pet.settings.value(xk, None)
        saved_y = self.pet.settings.value(yk, None)
        placed = False
        if saved_x is not None and saved_y is not None:
            try:
                sx, sy = int(saved_x), int(saved_y)
                if QGuiApplication.screenAt(QPoint(sx + 40, sy + 40)) is not None:
                    self.move(sx, sy)
                    placed = True
            except (TypeError, ValueError):
                pass
        if not placed:
            screen = QGuiApplication.screenAt(rect.center()) or QGuiApplication.primaryScreen()
            area = screen.availableGeometry()
            w, h = self.width(), self.height()
            if is_wide:
                x = area.left() + max(0, (area.width() - w) // 2)
                y = area.top() + max(0, (area.height() - h) // 2)
            else:
                x = rect.left() - w + 30
                if x < area.left():
                    x = rect.right() - 30
                x = max(area.left(), min(x, area.right() - w))
                y = max(area.top(), min(rect.bottom() - h + 20, area.bottom() - h))
            self.move(int(x), int(y))
        self.show()
        self.raise_()
        self.activateWindow()
        self.info.set_active(self.section == 'system')
        self._sync_responsive()
        self._sync_win_glass()
        QTimer.singleShot(0, self._sync_win_glass)
        self.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not getattr(self, "_switching_mode", False):
            if self.panel_mode == "wide":
                self.pet.settings.setValue("panel_wide_w", self.width())
                self.pet.settings.setValue("panel_wide_h", self.height())
            else:
                self.pet.settings.setValue("panel_w", self.width())
                self.pet.settings.setValue("panel_h", self.height())
        self._sync_responsive()
        self._sync_win_glass()

    def hideEvent(self, event):
        self.info.set_active(False)
        super().hideEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        r = QRectF(self.card.geometry())
        pal = palette()
        rad = 8 if (pal.get("glass") and sys.platform.startswith("win")) else 18
        card_path = QPainterPath()
        card_path.addRoundedRect(r, rad, rad)

        # 关键：阴影只画在卡片外圈（严格镂空卡片内部），避免 12 层阴影叠加在半透明玻璃背后把玻璃涂成不透明黑底
        if not pal.get("glass"):
            outer_clip = QPainterPath()
            outer_clip.addRect(QRectF(self.rect()))
            p.save()
            p.setClipPath(outer_clip.subtracted(card_path))
            sh = pal["shadow"]
            for i in range(12, 0, -1):
                p.setBrush(QColor(*sh))
                p.drawRoundedRect(r.adjusted(-i, -i + 4, i, i + 4), 18 + i, 18 + i)
            p.restore()
        else:
            # iOS 液态玻璃通透折射高光 + 顶部镜面亮边
            p.save()
            p.setClipPath(card_path)
            sheen = QLinearGradient(r.topLeft(), QPoint(int(r.left() + r.width() * 0.45), int(r.top() + min(180, r.height() * 0.4))))
            if pal.get("dark"):
                sheen.setColorAt(0.0, QColor(170, 214, 255, 36))
                sheen.setColorAt(0.45, QColor(255, 255, 255, 14))
                sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            else:
                sheen.setColorAt(0.0, QColor(255, 255, 255, 118))
                sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillRect(r, sheen)
            p.restore()
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(*pal["border_hi"]), 1.1))
            p.drawLine(QPoint(int(r.left() + rad), int(r.top() + 1)), QPoint(int(r.right() - rad), int(r.top() + 1)))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and event.position().y() < 64:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag is not None:
            self.move(event.globalPosition().toPoint() - self._drag)
            self._moved_manually = True
            event.accept()

    def mouseReleaseEvent(self, _event):
        if self._drag is not None and self._moved_manually:
            if self.panel_mode == "wide":
                self.pet.settings.setValue("panel_wide_x", self.x())
                self.pet.settings.setValue("panel_wide_y", self.y())
            else:
                self.pet.settings.setValue("panel_x", self.x())
                self.pet.settings.setValue("panel_y", self.y())
        self._drag = None

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)
