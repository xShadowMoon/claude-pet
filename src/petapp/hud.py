# -*- coding: utf-8 -*-
"""绘制 Claude 和 Codex 双行额度血条。

粗的那根是 5 小时窗口还剩多少，越少越红；细的那根是本周还剩多少。
点一下打开用量面板。
"""

import time

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .common import BAD, GOOD, WARN, WEEK, fmt_hm, palette, remain_rgb
from .providers import win_value_text

W = 228
ROW_H = 30
H = 62
MAX_EXTRA_ROWS = 4
LEVEL_RGB = {"good": GOOD, "warn": WARN, "bad": BAD, "none": (190, 180, 186)}


class QuotaHud(QWidget):
    clicked = Signal()

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setCursor(Qt.PointingHandCursor)
        self.resize(W, H)
        self.five = None
        self.five_reset = None
        self.week = None
        self.stale = False
        self.note = "额度 ?"
        self.codex_five = None
        self.codex_reset = None
        self.codex_week = None
        self.codex_stale = False
        self.codex_enabled = True
        self.extra_rows = []          # 除 Claude / Codex 以外的提供方状态列表
        self._claude_tip = ""
        self._codex_tip = ""
        self._font = QFont()
        self._font.setFamilies(["Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI"])
        self._font.setPixelSize(11)
        self._font.setBold(True)
        self._small = QFont(self._font)
        self._small.setBold(False)
        self._small.setPixelSize(10)

    def _sync_height(self):
        rows = 1 + (1 if self.codex_enabled else 0) + len(self.extra_rows)
        h = rows * ROW_H + 2
        if self.height() != h:
            self.resize(W, h)

    def set_quota(self, five=None, five_reset=None, week=None, stale=False, note="", tip="",
                  after_reset=False):
        self.five = five
        self.five_reset = five_reset
        self.after_reset = after_reset
        self.week = week
        self.stale = stale
        self.note = note or "额度 ?"
        self._claude_tip = tip
        self._update_tip()
        self.update()

    def set_codex(self, five=None, five_reset=None, week=None, stale=False, tip="", enabled=True):
        self.codex_five, self.codex_reset, self.codex_week = five, five_reset, week
        self.codex_stale, self.codex_enabled = stale, enabled
        self._codex_tip = tip
        self._sync_height()
        self._update_tip()
        self.update()

    def set_extra_providers(self, states):
        """接收其它已启用提供方的 state() 列表（如 Antigravity/Gemini、DeepSeek、自定义）。"""
        rows = [s for s in (states or []) if isinstance(s, dict) and s.get("kind") not in ("claude", "codex")]
        self.extra_rows = rows[:MAX_EXTRA_ROWS]
        self._sync_height()
        self._update_tip()
        self.update()

    def _update_tip(self):
        parts = ["Claude\n" + self._claude_tip]
        if self.codex_enabled and self._codex_tip:
            parts.append(self._codex_tip)
        for st in self.extra_rows:
            name = st.get("name") or st.get("id") or ""
            wins = st.get("windows") or []
            if wins:
                desc = " · ".join(f"{w.get('label', '')} {win_value_text(w)}".strip() for w in wins[:3])
                parts.append(f"{name}\n{desc}")
            else:
                parts.append(f"{name}\n{st.get('error') or '等数据'}")
        self.setToolTip("\n\n".join(parts))

    def set_claude_tip(self, tip):
        self._claude_tip = tip
        self._update_tip()

    def anchor_to(self, cx, bottom_y):
        self.move(int(cx - self.width() / 2), int(bottom_y - self.height()))

    def _sync_win_glass(self):
        if not self.isVisible():
            return
        try:
            from . import winutil
            from .common import get_theme, is_glass_theme
            t = get_theme()
            if is_glass_theme(t):
                dpr = self.devicePixelRatioF() or 1.0
                rect = (0, 0, int(self.width() * dpr), int(self.height() * dpr))
                winutil.apply_glass_effect(int(self.winId()), t, rect=rect, radius=int(8 * dpr))
            else:
                winutil.apply_glass_effect(int(self.winId()), "none")
        except Exception:
            pass

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_win_glass()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_win_glass()

    def apply_theme(self, _theme=None):
        self._sync_win_glass()
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()

    def paintEvent(self, _event):
        import sys
        from PySide6.QtGui import QLinearGradient, QPainterPath
        pal = palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        body = QRectF(0.5, 0.5, w - 1, h - 1)
        rad = 8 if (pal.get("glass") and sys.platform.startswith("win")) else (12 if pal.get("glass") else 9)
        alpha = int(pal.get("card_alpha", 236))
        p.setPen(QPen(QColor(*pal["border"]), 1.1))
        p.setBrush(QColor(*pal["card"], alpha))
        p.drawRoundedRect(body, rad, rad)
        if pal.get("glass"):
            path = QPainterPath()
            path.addRoundedRect(body, rad, rad)
            p.save()
            p.setClipPath(path)
            sheen = QLinearGradient(0, 0, 0, min(28, h * 0.45))
            sheen.setColorAt(0.0, QColor(255, 255, 255, 42 if pal.get("dark") else 125))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillRect(body, sheen)
            p.restore()
            p.setPen(QPen(QColor(*pal["border_hi"]), 0.9))
            p.drawLine(int(rad), 1, int(w - rad), 1)

        y = 1
        self._draw_row(p, y, "Claude", self.five, self.five_reset, self.week, self.stale, self.note,
                       getattr(self, "after_reset", False))
        y += ROW_H
        if self.codex_enabled:
            self._draw_row(p, y, "Codex", self.codex_five, self.codex_reset,
                           self.codex_week, self.codex_stale, "等待用量记录")
            y += ROW_H
        for st in self.extra_rows:
            self._draw_provider_row(p, y, st)
            y += ROW_H

    def _draw_row(self, p, y, label, used, reset, week, stale, note, after_reset=False):
        from . import brand_icons
        pal = palette()
        w = self.width()
        brand_icons.paint_brand_icon(p, label.lower(), QRectF(8, y + 3, 12, 12), grey=stale or (used is None), name=label)
        p.setFont(self._font)
        p.setPen(QColor(*(pal["muted"] if stale else pal["ink"])))
        if used is None:
            p.drawText(QRectF(23, y + 2, w - 31, 20), Qt.AlignLeft | Qt.AlignVCenter, f"{label} · {note}")
            return
        remain = max(0.0, 100.0 - used)
        p.drawText(QRectF(23, y + 2, w - 31, 14), Qt.AlignLeft | Qt.AlignVCenter, f"{label} 5h 剩{remain:.0f}%")
        left = (reset or 0) - time.time()
        p.setFont(self._small)
        p.setPen(QColor(*pal["muted"]))
        if after_reset:
            suffix = "已重置，等刷新"
        else:
            suffix = f"{fmt_hm(left)} 重置" if left > 0 else "待更新"
        p.drawText(QRectF(8, y + 2, w - 16, 14), Qt.AlignRight | Qt.AlignVCenter, suffix)
        self._bar(p, QRectF(8, y + 17, w - 16, 5), remain / 100.0, QColor(*remain_rgb(remain)))
        if week is not None:
            self._bar(p, QRectF(8, y + 24, w - 16, 3), max(0.0, 100.0 - week) / 100.0, QColor(*WEEK))

    def _draw_provider_row(self, p, y, st):
        from . import brand_icons
        pal = palette()
        w = self.width()
        wins = st.get("windows") or []
        name = (st.get("name") or st.get("id") or "").replace(" (AG)", "").strip()
        kind = st.get("kind") or st.get("id") or ""
        brand_icons.paint_brand_icon(p, kind, QRectF(8, y + 3, 12, 12), grey=(not wins), name=name)
        p.setFont(self._font)
        if not wins:
            p.setPen(QColor(*pal["muted"]))
            p.drawText(QRectF(23, y + 2, w - 31, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       f"{name} · {st.get('error') or '等数据'}")
            return
        main = wins[0]
        p.setPen(QColor(*pal["ink"]))
        p.drawText(QRectF(23, y + 2, w - 31, 14), Qt.AlignLeft | Qt.AlignVCenter,
                   f"{name} {win_value_text(main)}")
        reset = main.get("resets_at")
        left = (reset or 0) - time.time()
        p.setFont(self._small)
        p.setPen(QColor(*pal["muted"]))
        if main.get("after_reset"):
            suffix = "已重置，等刷新"
        elif left > 0:
            suffix = f"{fmt_hm(left)} 重置"
        else:
            suffix = main.get("label") or ""
        if suffix:
            p.drawText(QRectF(8, y + 2, w - 16, 14), Qt.AlignRight | Qt.AlignVCenter, suffix)
        frac = main.get("frac")
        rgb = LEVEL_RGB.get(main.get("level"), LEVEL_RGB["none"])
        self._bar(p, QRectF(8, y + 17, w - 16, 5), 0.0 if frac is None else frac, QColor(*rgb))
        if len(wins) > 1 and wins[1].get("frac") is not None:
            self._bar(p, QRectF(8, y + 24, w - 16, 3), wins[1]["frac"], QColor(*WEEK))

    @staticmethod
    def _bar(p, rect, frac, color):
        rad = rect.height() / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(*palette()["bar_bg"]))
        p.drawRoundedRect(rect, rad, rad)
        frac = max(0.0, min(1.0, frac))
        if frac > 0:
            p.setBrush(color)
            p.drawRoundedRect(QRectF(rect.x(), rect.y(), max(rect.height(), rect.width() * frac), rect.height()),
                              rad, rad)
