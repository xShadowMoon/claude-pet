# -*- coding: utf-8 -*-
"""零外部依赖的官方风格矢量品牌图标渲染器（Claude / OpenAI Codex / Gemini / DeepSeek 鲸鱼 / Copilot / Cursor / OpenCode / Cline / 自定义预设）。

支持直接绘制到任意 QPainter（高 DPI 矢量不发糊）或生成缓存的 QPixmap / QIcon 供按钮与卡片标题使用。
"""

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QIcon, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap)

BRAND_COLORS = {
    "claude": (224, 124, 92),
    "codex": (54, 184, 168),
    "antigravity": (96, 148, 255),
    "gemini": (96, 148, 255),
    "gemini_cli": (96, 148, 255),
    "deepseek": (77, 107, 254),
    "copilot": (146, 126, 250),
    "cursor": (92, 172, 255),
    "opencode": (76, 196, 150),
    "cline": (245, 176, 68),
    "openrouter": (122, 114, 246),
    "siliconflow": (118, 102, 244),
    "kimi": (92, 156, 255),
    "zhipu": (66, 134, 246),
    "minimax": (242, 110, 136),
    "custom": (82, 188, 128),
}

_PIX_CACHE = {}


def resolve_brand_key(kind="", name=""):
    """把 provider kind / 显示名称映射为标准品牌图标键。"""
    k = str(kind or "").strip().lower()
    if k.startswith("agent:"):
        k = k[6:]
    n = str(name or "").strip().lower()
    for direct in ("claude", "codex", "antigravity", "gemini_cli", "gemini", "deepseek", "copilot", "cursor", "opencode", "cline"):
        if k == direct:
            return "gemini" if direct in ("antigravity", "gemini_cli") else direct
    # 自定义接口或外部 Agent 按名称智能匹配品牌
    hints = (
        ("deepseek", "deepseek"),
        ("claude", "claude"),
        ("codex", "codex"),
        ("openai", "codex"),
        ("gemini", "gemini"),
        ("antigravity", "gemini"),
        ("copilot", "copilot"),
        ("cursor", "cursor"),
        ("opencode", "opencode"),
        ("cline", "cline"),
        ("roo", "cline"),
        ("openrouter", "openrouter"),
        ("silicon", "siliconflow"),
        ("硅基", "siliconflow"),
        ("kimi", "kimi"),
        ("moonshot", "kimi"),
        ("智谱", "zhipu"),
        ("zhipu", "zhipu"),
        ("glm", "zhipu"),
        ("minimax", "minimax"),
    )
    for needle, target in hints:
        if needle in n or needle in k:
            return target
    return "custom"


def _draw_claude(p, cx, cy, r, col):
    """Claude 12 芒太阳星徽。"""
    p.setBrush(Qt.NoBrush)
    for i in range(12):
        ang = math.radians(i * 30 - 90)
        outer = r * (0.94 if i % 2 == 0 else 0.76)
        inner = r * 0.22
        w = max(1.0, r * (0.19 if i % 2 == 0 else 0.15))
        p.setPen(QPen(col, w, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(
            QPointF(cx + math.cos(ang) * inner, cy + math.sin(ang) * inner),
            QPointF(cx + math.cos(ang) * outer, cy + math.sin(ang) * outer),
        )
    p.setPen(Qt.NoPen)
    p.setBrush(col)
    p.drawEllipse(QPointF(cx, cy), r * 0.24, r * 0.24)


def _draw_codex(p, cx, cy, r, col):
    """OpenAI / Codex 六瓣交织花结。"""
    stroke = max(1.1, r * 0.19)
    p.setPen(QPen(col, stroke, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    orbit = r * 0.36
    petal_r = r * 0.44
    for i in range(6):
        ang = math.radians(i * 60 - 90)
        px = cx + math.cos(ang) * orbit
        py = cy + math.sin(ang) * orbit
        p.drawArc(
            QRectF(px - petal_r, py - petal_r, petal_r * 2, petal_r * 2),
            int((-i * 60 - 15) * 16),
            int(215 * 16),
        )


def _draw_gemini(p, cx, cy, r, col, grey=False):
    """Google Gemini 四角内凹星芒（渐变蓝紫）。"""
    path = QPainterPath()
    k = r * 0.18
    d = r * 0.96
    path.moveTo(cx, cy - d)
    path.cubicTo(cx + k, cy - k, cx + k, cy - k, cx + d, cy)
    path.cubicTo(cx + k, cy + k, cx + k, cy + k, cx, cy + d)
    path.cubicTo(cx - k, cy + k, cx - k, cy + k, cx - d, cy)
    path.cubicTo(cx - k, cy - k, cx - k, cy - k, cx, cy - d)
    path.closeSubpath()
    p.setPen(Qt.NoPen)
    if grey:
        p.setBrush(col)
    else:
        g = QLinearGradient(cx - r, cy - r, cx + r, cy + r)
        g.setColorAt(0.0, QColor(66, 138, 255))
        g.setColorAt(0.55, QColor(124, 128, 255))
        g.setColorAt(1.0, QColor(186, 118, 248))
        p.setBrush(g)
    p.drawPath(path)


def _draw_deepseek(p, cx, cy, r, col):
    """DeepSeek 官方蓝鲸剪影。"""
    # 归一化坐标 [-1, 1] -> 屏幕坐标
    def pt(nx, ny):
        return QPointF(cx + nx * r, cy + ny * r)

    body = QPainterPath()
    # 鲸头（左） -> 鲸背 -> 尾柄 -> 翘尾鳍（右） -> 鲸腹 -> 回到鲸头
    body.moveTo(pt(-0.88, 0.08))
    body.cubicTo(pt(-0.88, -0.58), pt(-0.22, -0.78), pt(0.24, -0.34))
    # 小背鳍凸起与尾柄
    body.cubicTo(pt(0.42, -0.16), pt(0.56, -0.10), pt(0.72, -0.44))
    # 尾鳍上叉
    body.cubicTo(pt(0.84, -0.62), pt(0.98, -0.48), pt(0.84, -0.12))
    # 尾鳍下叉
    body.cubicTo(pt(0.96, 0.06), pt(0.92, 0.28), pt(0.68, 0.16))
    # 鲸腹弧线
    body.cubicTo(pt(0.44, 0.44), pt(-0.08, 0.66), pt(-0.56, 0.56))
    body.cubicTo(pt(-0.78, 0.50), pt(-0.88, 0.34), pt(-0.88, 0.08))
    body.closeSubpath()

    p.setPen(Qt.NoPen)
    p.setBrush(col)
    p.drawPath(body)

    # 白色小眼睛 + 嘴角微弧，小尺寸也超萌超清晰
    eye_r = max(0.9, r * 0.12)
    p.setBrush(QColor(255, 255, 255, 235))
    p.drawEllipse(pt(-0.46, -0.06), eye_r, eye_r)

    # 头部小水花/腹纹
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 175), max(0.8, r * 0.10), Qt.SolidLine, Qt.RoundCap))
    p.drawArc(
        QRectF(cx - r * 0.72, cy + r * 0.10, r * 0.68, r * 0.36),
        int(205 * 16),
        int(115 * 16),
    )


def _draw_copilot(p, cx, cy, r, col):
    """GitHub Copilot 飞行员护目镜徽标。"""
    # 外轮廓头盔/面罩
    p.setPen(Qt.NoPen)
    p.setBrush(col)
    visor = QPainterPath()
    visor.addRoundedRect(QRectF(cx - r * 0.88, cy - r * 0.46, r * 1.76, r * 1.06), r * 0.42, r * 0.42)
    p.drawPath(visor)
    # 顶部小帽檐弧线
    p.setPen(QPen(col, max(1.1, r * 0.18), Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(cx - r * 0.62, cy - r * 0.82, r * 1.24, r * 0.84), 15 * 16, 150 * 16)
    # 左右两只发光镜片
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 230))
    lw, lh = r * 0.48, r * 0.56
    p.drawRoundedRect(QRectF(cx - r * 0.60, cy - lh * 0.44, lw, lh), r * 0.22, r * 0.22)
    p.drawRoundedRect(QRectF(cx + r * 0.12, cy - lh * 0.44, lw, lh), r * 0.22, r * 0.22)
    # 瞳孔竖条
    p.setBrush(col)
    pw, ph = r * 0.16, r * 0.30
    p.drawRoundedRect(QRectF(cx - r * 0.44, cy - ph * 0.44, pw, ph), pw / 2, pw / 2)
    p.drawRoundedRect(QRectF(cx + r * 0.28, cy - ph * 0.44, pw, ph), pw / 2, pw / 2)


def _draw_cursor(p, cx, cy, r, col):
    """Cursor 3D 菱形立方体。"""
    pts = [QPointF(cx + math.cos(math.radians(a)) * r * 0.88, cy + math.sin(math.radians(a)) * r * 0.88)
           for a in (-90, -30, 30, 90, 150, 210)]
    hex_path = QPainterPath()
    hex_path.moveTo(pts[0])
    for pt in pts[1:]:
        hex_path.lineTo(pt)
    hex_path.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(col.red(), col.green(), col.blue(), 195))
    p.drawPath(hex_path)
    # 亮色顶面
    top_face = QPainterPath()
    top_face.moveTo(pts[0])
    top_face.lineTo(pts[1])
    top_face.lineTo(QPointF(cx, cy))
    top_face.lineTo(pts[5])
    top_face.closeSubpath()
    p.setBrush(QColor(255, 255, 255, 130))
    p.drawPath(top_face)
    p.setPen(QPen(QColor(255, 255, 255, 200), max(0.9, r * 0.11)))
    p.drawLine(QPointF(cx, cy), pts[3])


def _draw_opencode(p, cx, cy, r, col):
    """OpenCode 终端 >_ 徽标。"""
    p.setPen(QPen(col, max(1.1, r * 0.18), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(cx - r * 0.82, cy - r * 0.68, r * 1.64, r * 1.36), r * 0.28, r * 0.28)
    p.drawLine(QPointF(cx - r * 0.42, cy - r * 0.26), QPointF(cx - r * 0.08, cy))
    p.drawLine(QPointF(cx - r * 0.08, cy), QPointF(cx - r * 0.42, cy + r * 0.26))
    p.drawLine(QPointF(cx + r * 0.06, cy + r * 0.26), QPointF(cx + r * 0.44, cy + r * 0.26))


def _draw_cline(p, cx, cy, r, col):
    """Cline / Roo 闪电徽标。"""
    bolt = QPainterPath()
    bolt.moveTo(cx + r * 0.14, cy - r * 0.90)
    bolt.lineTo(cx - r * 0.56, cy + r * 0.08)
    bolt.lineTo(cx - r * 0.04, cy + r * 0.08)
    bolt.lineTo(cx - r * 0.18, cy + r * 0.90)
    bolt.lineTo(cx + r * 0.56, cy - r * 0.12)
    bolt.lineTo(cx + r * 0.04, cy - r * 0.12)
    bolt.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(col)
    p.drawPath(bolt)


def _draw_openrouter(p, cx, cy, r, col):
    """OpenRouter 路由分叉节点图标。"""
    p.setPen(QPen(col, max(1.1, r * 0.18), Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(cx - r * 0.66, cy), QPointF(cx + r * 0.54, cy - r * 0.52))
    p.drawLine(QPointF(cx - r * 0.66, cy), QPointF(cx + r * 0.54, cy + r * 0.52))
    p.setPen(Qt.NoPen)
    p.setBrush(col)
    nr = r * 0.24
    for px, py in ((cx - r * 0.62, cy), (cx + r * 0.56, cy - r * 0.52), (cx + r * 0.56, cy + r * 0.52)):
        p.drawEllipse(QPointF(px, py), nr, nr)


def _draw_kimi(p, cx, cy, r, col):
    """Kimi / Moonshot 弯月徽标。"""
    outer = QPainterPath()
    outer.addEllipse(QPointF(cx, cy), r * 0.80, r * 0.80)
    cut = QPainterPath()
    cut.addEllipse(QPointF(cx + r * 0.34, cy - r * 0.20), r * 0.66, r * 0.66)
    p.setPen(Qt.NoPen)
    p.setBrush(col)
    p.drawPath(outer.subtracted(cut))


def _draw_custom(p, cx, cy, r, col):
    """通用 API 菱形节点图标。"""
    d = QPainterPath()
    d.moveTo(cx, cy - r * 0.84)
    d.lineTo(cx + r * 0.84, cy)
    d.lineTo(cx, cy + r * 0.84)
    d.lineTo(cx - r * 0.84, cy)
    d.closeSubpath()
    p.setPen(QPen(col, max(1.1, r * 0.17), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(QColor(col.red(), col.green(), col.blue(), 64))
    p.drawPath(d)
    p.setPen(Qt.NoPen)
    p.setBrush(col)
    p.drawEllipse(QPointF(cx, cy), r * 0.24, r * 0.24)


def paint_brand_icon(painter, kind="", rect=None, color=None, grey=False, name=""):
    """在 QPainter 指定 QRectF 内绘制高清矢量品牌图标。"""
    if rect is None:
        return
    bk = resolve_brand_key(kind, name)
    if grey:
        col = QColor(152, 158, 174)
    elif color is not None:
        col = QColor(*color) if isinstance(color, (tuple, list)) else QColor(color)
    else:
        col = QColor(*BRAND_COLORS.get(bk, BRAND_COLORS["custom"]))

    cx = rect.center().x()
    cy = rect.center().y()
    r = min(rect.width(), rect.height()) * 0.48
    if r <= 0.5:
        return

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    if bk == "claude":
        _draw_claude(painter, cx, cy, r, col)
    elif bk == "codex":
        _draw_codex(painter, cx, cy, r, col)
    elif bk == "gemini":
        _draw_gemini(painter, cx, cy, r, col, grey=grey)
    elif bk == "deepseek":
        _draw_deepseek(painter, cx, cy, r, col)
    elif bk == "copilot":
        _draw_copilot(painter, cx, cy, r, col)
    elif bk == "cursor":
        _draw_cursor(painter, cx, cy, r, col)
    elif bk == "opencode":
        _draw_opencode(painter, cx, cy, r, col)
    elif bk == "cline":
        _draw_cline(painter, cx, cy, r, col)
    elif bk == "openrouter":
        _draw_openrouter(painter, cx, cy, r, col)
    elif bk == "kimi":
        _draw_kimi(painter, cx, cy, r, col)
    else:
        _draw_custom(painter, cx, cy, r, col)
    painter.restore()


def brand_pixmap(kind="", size=16, grey=False, name=""):
    """生成带 2x 超采样的缓存品牌图标 QPixmap。"""
    bk = resolve_brand_key(kind, name)
    sz = max(10, int(size))
    key = (bk, sz, bool(grey))
    cached = _PIX_CACHE.get(key)
    if cached is not None:
        return cached
    dpr = 2
    pm = QPixmap(sz * dpr, sz * dpr)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    try:
        paint_brand_icon(p, bk, QRectF(0.5, 0.5, sz - 1.0, sz - 1.0), grey=grey)
    finally:
        p.end()
    _PIX_CACHE[key] = pm
    return pm


def brand_qicon(kind="", size=16, grey=False, name=""):
    """返回可直接用于 QPushButton.setIcon / QCheckBox.setIcon 的官方矢量品牌 QIcon。"""
    return QIcon(brand_pixmap(kind, size=size, grey=grey, name=name))
