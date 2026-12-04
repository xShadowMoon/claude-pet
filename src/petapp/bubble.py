# -*- coding: utf-8 -*-
"""绘制角色气泡及每轮用量提示。

单独一个透明窗口，鼠标点不到它，只负责显示文字。
主文字下面还能挂一行灰色小字，比如这一轮花了多少。
"""

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

PAD_X = 14
PAD_Y = 9
TAIL_H = 9
RADIUS = 12
MAX_W = 300
MIN_W = 46
SUB_GAP = 6
MIN_READ_MS = 5000
MAX_READ_MS = 14000
HOVER_HOLD_MS = 1500


def reading_duration_ms(text, sub="", base_ms=0):
    """按文字长度计算舒适阅读时长（5s ~ 14s），短消息不闪退、长消息看得完。"""
    n = len((text or "").strip()) + len((sub or "").strip())
    auto = max(MIN_READ_MS, min(MAX_READ_MS, 4800 + n * 135))
    return max(int(base_ms or 0), auto)


class Bubble(QWidget):
    def __init__(self, parent=None):
        super().__init__(None)
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowTransparentForInput
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        self.text = ""
        self.lines = []
        self.sub = ""
        self.sub_lines = []
        self._font = QFont()
        self._font.setFamilies(["Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI"])
        self._font.setPixelSize(14)
        self._sub_font = QFont(self._font)
        self._sub_font.setPixelSize(12)
        self._line_h = 18
        self._sub_h = 16
        self._last_duration_ms = 0

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._on_timeout)

    def _is_hovered(self, cursor_pos=None):
        pos = cursor_pos if cursor_pos is not None else QCursor.pos()
        return self.isVisible() and self.frameGeometry().contains(pos)

    def _on_timeout(self):
        # 保持鼠标穿透不挡点击，同时指针停在气泡上时暂不消失，方便慢慢读完
        if self._is_hovered():
            self._hide_timer.start(HOVER_HOLD_MS)
            return
        self.hide()

    # ------------------------------------------------------------------
    def say(self, text, duration_ms=5200, sub=None):
        text = (text or "").strip()
        if not text:
            self.dismiss()
            return
        if len(text) > 120:
            text = text[:117] + "…"
        self.text = text
        self.sub = (sub or "").strip()
        self._layout_text()
        self.update()
        self.show()
        self.raise_()
        if duration_ms > 0:
            dur = reading_duration_ms(self.text, self.sub, base_ms=duration_ms)
            self._last_duration_ms = dur
            self._hide_timer.start(dur)
        else:
            self._last_duration_ms = 0
            self._hide_timer.stop()

    def set_sub(self, sub, extend_ms=0):
        """给正在显示的气泡补一行小字。气泡已经收起来了就返回 False。"""
        if not self.isVisible():
            return False
        self.sub = (sub or "").strip()
        self._layout_text()
        self.update()
        if self._hide_timer.isActive():
            rem = max(0, self._hide_timer.remainingTime())
            extra = max(int(extend_ms or 0), 2500)
            self._hide_timer.start(min(MAX_READ_MS, rem + extra))
        return True

    def dismiss(self):
        self._hide_timer.stop()
        self.hide()

    # ------------------------------------------------------------------
    @staticmethod
    def _wrap(fm, text, max_w):
        lines = []
        for para in text.split("\n"):
            if not para:
                lines.append("")
                continue
            cur = ""
            for ch in para:
                if fm.horizontalAdvance(cur + ch) > max_w and cur:
                    lines.append(cur)
                    cur = ch
                else:
                    cur += ch
            lines.append(cur)
        return lines

    def _layout_text(self):
        fm = QFontMetrics(self._font)
        sfm = QFontMetrics(self._sub_font)
        max_text_w = MAX_W - PAD_X * 2

        lines = self._wrap(fm, self.text, max_text_w)
        self.lines = lines[:6]
        if len(lines) > 6:
            self.lines[-1] = self.lines[-1][:-1] + "…"
        sub = self._wrap(sfm, self.sub, max_text_w) if self.sub else []
        self.sub_lines = sub[:2]
        if len(sub) > 2:
            self.sub_lines[-1] = self.sub_lines[-1][:-1] + "…"

        widths = [fm.horizontalAdvance(s) for s in self.lines]
        widths += [sfm.horizontalAdvance(s) for s in self.sub_lines]
        text_w = max(widths or [0])
        self._line_h = fm.height() + 2
        self._sub_h = sfm.height() + 1
        w = max(MIN_W, min(MAX_W, text_w + PAD_X * 2))
        h = self._line_h * len(self.lines) + PAD_Y * 2 + TAIL_H
        if self.sub_lines:
            h += SUB_GAP + self._sub_h * len(self.sub_lines)
        self.resize(int(w), int(h))

    def anchor_to(self, cx, bottom_y):
        """把气泡的尖尖对准 (cx, bottom_y)。"""
        x = int(cx - self.width() / 2)
        y = int(bottom_y - self.height())
        self.move(x, y)

    # ------------------------------------------------------------------
    def paintEvent(self, _event):
        from .common import palette
        pal = palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        w = self.width()
        h = self.height()
        body = QRectF(0.5, 0.5, w - 1, h - TAIL_H - 1)

        path = QPainterPath()
        path.addRoundedRect(body, RADIUS, RADIUS)

        tail = QPainterPath()
        cx = w / 2
        tail.moveTo(cx - 7, body.bottom() - 1)
        tail.lineTo(cx, h - 1)
        tail.lineTo(cx + 7, body.bottom() - 1)
        tail.closeSubpath()
        path = path.united(tail)

        p.setPen(QPen(QColor(*pal["border"]), 1.2))
        p.setBrush(QColor(*pal["card"], int(pal.get("card_alpha", 244))))
        p.drawPath(path)
        if pal.get("glass"):
            from PySide6.QtGui import QLinearGradient
            p.save()
            p.setClipPath(path)
            sheen = QLinearGradient(0, 0, 0, min(26, body.height() * 0.45))
            sheen.setColorAt(0.0, QColor(255, 255, 255, 42 if pal.get("dark") else 125))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillRect(body, sheen)
            p.restore()
            p.setPen(QPen(QColor(*pal["border_hi"]), 0.9))
            p.drawLine(QPointF(RADIUS, 1.0), QPointF(w - RADIUS, 1.0))

        p.setFont(self._font)
        p.setPen(QColor(*pal["ink"]))
        y = PAD_Y
        for line in self.lines:
            p.drawText(QRectF(PAD_X, y, w - PAD_X * 2, self._line_h),
                       Qt.AlignLeft | Qt.AlignVCenter, line)
            y += self._line_h

        if self.sub_lines:
            y += SUB_GAP / 2
            p.setPen(QPen(QColor(*pal["sep"]), 1))
            p.drawLine(QPointF(PAD_X, y), QPointF(w - PAD_X, y))
            y += SUB_GAP / 2
            p.setFont(self._sub_font)
            p.setPen(QColor(*pal["muted"]))
            for line in self.sub_lines:
                p.drawText(QRectF(PAD_X, y, w - PAD_X * 2, self._sub_h),
                           Qt.AlignLeft | Qt.AlignVCenter, line)
                y += self._sub_h
