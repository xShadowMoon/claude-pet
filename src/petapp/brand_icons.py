# -*- coding: utf-8 -*-
"""官方品牌图标加载与渲染器（Claude / OpenAI Codex / Gemini / DeepSeek / GitHub Copilot / Cursor / OpenCode / Cline / OpenRouter / Kimi / 硅基流动 / 智谱 / MiniMax）。

直接加载 assets/brands/ 中基于官方矢量 SVG 预渲染的高清透明 PNG（128x128 RGBA），
深色主题自动匹配浅色反白版（如 OpenAI / Copilot / Cursor / Kimi），离线或打包后零外部依赖。
"""

import base64
import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from . import common
from .brand_icons_data import BRAND_PNG_B64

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

_RAW_CACHE = {}     # (brand_key, dark_bool) -> QPixmap | None
_PIX_CACHE = {}     # (brand_key, size_px, grey_bool, dark_bool) -> QPixmap


def _brands_dir():
    return os.path.join(common.ASSET_DIR, "brands")


def resolve_brand_key(kind="", name=""):
    """把 provider kind / 显示名称映射为标准品牌图标键。"""
    k = str(kind or "").strip().lower()
    if k.startswith("agent:"):
        k = k[6:]
    n = str(name or "").strip().lower()
    for direct in ("claude", "codex", "antigravity", "gemini_cli", "gemini",
                   "deepseek", "copilot", "cursor", "opencode", "cline"):
        if k == direct:
            return "gemini" if direct in ("antigravity", "gemini_cli") else direct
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


def _load_official_pixmap(brand_key, dark=False):
    """加载对应官方品牌图标 PNG；优先读磁盘 assets/brands/（方便覆盖），缺失时直接读内嵌 PNG 字节。"""
    cache_key = (brand_key, bool(dark))
    if cache_key in _RAW_CACHE:
        return _RAW_CACHE[cache_key]
    bdir = _brands_dir()
    names = ([f"{brand_key}_dark", brand_key] if dark else [brand_key])
    pm = None
    for stem in names:
        path = os.path.join(bdir, f"{stem}.png")
        if os.path.isfile(path):
            loaded = QPixmap(path)
            if not loaded.isNull():
                pm = loaded
                break
        b64 = BRAND_PNG_B64.get(stem)
        if b64:
            loaded = QPixmap()
            if loaded.loadFromData(base64.b64decode(b64), "PNG") and not loaded.isNull():
                pm = loaded
                break
    _RAW_CACHE[cache_key] = pm
    return pm


def _tint_grey(pm):
    """把官方图标柔和去色为灰态（用于未登录/不可用状态），保留官方原轮廓。"""
    out = QPixmap(pm.size())
    out.fill(Qt.transparent)
    p = QPainter(out)
    try:
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawPixmap(0, 0, pm)
        p.setCompositionMode(QPainter.CompositionMode_SourceIn)
        p.fillRect(out.rect(), QColor(152, 158, 174, 215))
    finally:
        p.end()
    return out


def _draw_custom(p, cx, cy, r, col):
    """未知自定义 API 的通用菱形节点图标。"""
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


def paint_brand_icon(painter, kind="", rect=None, color=None, grey=False, name="", dark=None):
    """在 QPainter 指定 QRectF 内绘制高清官方品牌图标。"""
    if rect is None:
        return
    side = min(rect.width(), rect.height())
    if side <= 1.0:
        return
    bk = resolve_brand_key(kind, name)
    is_dark = common.is_dark_theme() if dark is None else bool(dark)

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    src = _load_official_pixmap(bk, dark=is_dark)
    if src is not None and not src.isNull():
        draw_pm = _tint_grey(src) if grey else src
        target = QRectF(
            rect.center().x() - side / 2.0,
            rect.center().y() - side / 2.0,
            side,
            side,
        )
        painter.drawPixmap(target, draw_pm, QRectF(draw_pm.rect()))
    else:
        if grey:
            col = QColor(152, 158, 174)
        elif color is not None:
            col = QColor(*color) if isinstance(color, (tuple, list)) else QColor(color)
        else:
            col = QColor(*BRAND_COLORS.get(bk, BRAND_COLORS["custom"]))
        _draw_custom(painter, rect.center().x(), rect.center().y(), side * 0.48, col)

    painter.restore()


def brand_pixmap(kind="", size=16, grey=False, name="", dark=None):
    """生成带 2x 超采样的缓存官方品牌图标 QPixmap。"""
    bk = resolve_brand_key(kind, name)
    sz = max(10, int(size))
    is_dark = common.is_dark_theme() if dark is None else bool(dark)
    key = (bk, sz, bool(grey), is_dark)
    cached = _PIX_CACHE.get(key)
    if cached is not None:
        return cached
    dpr = 2
    pm = QPixmap(sz * dpr, sz * dpr)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    try:
        paint_brand_icon(p, bk, QRectF(0.5, 0.5, sz - 1.0, sz - 1.0), grey=grey, dark=is_dark)
    finally:
        p.end()
    _PIX_CACHE[key] = pm
    return pm


def brand_qicon(kind="", size=16, grey=False, name="", dark=None):
    """返回可直接用于 QPushButton.setIcon / QCheckBox.setIcon 的官方品牌 QIcon。"""
    return QIcon(brand_pixmap(kind, size=size, grey=grey, name=name, dark=dark))
