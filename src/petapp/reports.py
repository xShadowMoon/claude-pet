# -*- coding: utf-8 -*-
"""统一用量数据导出（CSV / JSON）与主题适配分享卡片（PNG）渲染。"""

import csv
import datetime
import json
import os

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPen

from .common import APP_VERSION, fmt_money, fmt_tokens, get_theme, is_dark_theme, palette, provider_rgb

FONT_FAMILIES = ["Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI"]

RANGE_TITLES = {
    "today": "今日用量",
    "r7": "近 7 天用量",
    "r30": "近 30 天用量",
    "month": "本月用量",
    "all": "全部历史用量",
}


def range_title(range_key):
    return RANGE_TITLES.get(str(range_key or "r30"), "AI 用量报告")


def _pct_val(raw_val, part=0.0, total=0.0):
    """把 0..1 比例或 0..100 百分比统一规范为 0..100 数值。"""
    if raw_val is not None:
        try:
            v = float(raw_val)
            return v * 100.0 if 0.0 <= v <= 1.0 else v
        except (TypeError, ValueError):
            pass
    if total and total > 0:
        return 100.0 * float(part or 0.0) / float(total)
    return 0.0


def export_stats_csv(uni, dest_path, range_key="r30"):
    """将统一统计导出为 Excel 友好的 UTF-8-SIG CSV 文件。"""
    dest_path = os.path.abspath(str(dest_path))
    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
    uni = uni or {}
    kpis = uni.get("kpis") or {}
    total_tok = int(kpis.get("tokens") or 0)

    with open(dest_path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Claude Pet 用量报告", range_title(range_key), datetime.date.today().isoformat(), f"v{APP_VERSION}"])
        w.writerow([])

        w.writerow(["[全局摘要]"])
        w.writerow(["总 Tokens", "估算费用 (USD)", "缓存命中率 (%)", "活跃天数", "连续活跃天数", "消息数", "会话数"])
        w.writerow([
            total_tok,
            round(float(kpis.get("cost") or 0.0), 4),
            round(_pct_val(kpis.get("cache_hit")), 1),
            int(kpis.get("active_days") or 0),
            int(kpis.get("streak") or 0),
            int(kpis.get("msgs") or 0),
            int(kpis.get("nsessions") or kpis.get("sessions") or 0),
        ])
        w.writerow([])

        w.writerow(["[按平台汇总]"])
        w.writerow(["平台", "Tokens", "估算费用 (USD)", "消息数", "缓存命中率 (%)", "占比 (%)"])
        for sec in uni.get("platform_sections") or []:
            stok = int(sec.get("tokens") or 0)
            w.writerow([
                sec.get("name") or sec.get("id") or "",
                stok,
                round(float(sec.get("cost") or 0.0), 4),
                int(sec.get("msgs") or 0),
                round(_pct_val(sec.get("cache_hit")), 1),
                round(_pct_val(sec.get("share") if sec.get("share") is not None else sec.get("pct"), stok, total_tok), 1),
            ])
        w.writerow([])

        w.writerow(["[按模型汇总]"])
        w.writerow(["模型", "Tokens", "估算费用 (USD)", "消息数", "占比 (%)"])
        for m in uni.get("models") or []:
            mtok = int(m.get("tokens") or 0)
            w.writerow([
                m.get("name") or "",
                mtok,
                round(float(m.get("cost") or 0.0), 4),
                int(m.get("msgs") or 0),
                round(_pct_val(m.get("share") if m.get("share") is not None else m.get("pct"), mtok, total_tok), 1),
            ])
        w.writerow([])

        w.writerow(["[每日明细]"])
        w.writerow(["日期", "总 Tokens", "总费用 (USD)", "各平台明细"])
        for row in uni.get("daily_series") or []:
            by_t = row.get("by_tool") or {}
            if not row.get("tokens") and not row.get("cost"):
                continue
            parts = [f"{k}:{int(v[0])}" for k, v in by_t.items() if isinstance(v, (list, tuple)) and v and v[0]]
            w.writerow([
                row.get("date") or "",
                int(row.get("tokens") or 0),
                round(float(row.get("cost") or 0.0), 4),
                " | ".join(parts),
            ])
    return dest_path


def export_stats_json(uni, dest_path, range_key="r30"):
    """将统一统计导出为结构化 JSON 文件。"""
    dest_path = os.path.abspath(str(dest_path))
    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
    uni = uni or {}
    kpis = uni.get("kpis") or {}
    total_tok = int(kpis.get("tokens") or 0)
    payload = {
        "app": "claude-pet",
        "version": APP_VERSION,
        "exported_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "range": str(range_key or "r30"),
        "range_title": range_title(range_key),
        "kpis": kpis,
        "today_totals": uni.get("today_totals") or [0, 0.0],
        "month_totals": uni.get("month_totals") or [0, 0.0],
        "platform_sections": [
            {
                "id": s.get("id"),
                "name": s.get("name"),
                "tokens": int(s.get("tokens") or 0),
                "cost": round(float(s.get("cost") or 0.0), 4),
                "msgs": int(s.get("msgs") or 0),
                "cache_hit_pct": round(_pct_val(s.get("cache_hit")), 1),
                "pct": round(_pct_val(s.get("share") if s.get("share") is not None else s.get("pct"), s.get("tokens") or 0, total_tok), 1),
                "models": s.get("models") or [],
            }
            for s in (uni.get("platform_sections") or [])
        ],
        "models": uni.get("models") or [],
        "daily_series": [
            r for r in (uni.get("daily_series") or [])
            if (r.get("tokens") or 0) > 0 or (r.get("cost") or 0.0) > 0
        ],
    }
    with open(dest_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    return dest_path


def _font(px, bold=False):
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPixelSize(px)
    f.setBold(bold)
    return f


def render_usage_report_image(uni, theme=None, range_key="r30", pet_name="Hanaki", width=760, height=520):
    """渲染高清晰度主题适配 AI 用量汇总分享卡片（QImage，可直接存 PNG 或复制剪贴板）。"""
    uni = uni or {}
    t = theme or get_theme()
    pal = palette(t)
    dark = is_dark_theme(t)

    img = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)

    # 1. 外层渐变画布
    bg_grad = QLinearGradient(0, 0, width, height)
    if t == "dark":
        bg_grad.setColorAt(0.0, QColor(34, 22, 38))
        bg_grad.setColorAt(1.0, QColor(20, 16, 26))
    elif t == "glass_dark":
        bg_grad.setColorAt(0.0, QColor(22, 34, 58))
        bg_grad.setColorAt(1.0, QColor(14, 18, 32))
    elif t == "glass_light":
        bg_grad.setColorAt(0.0, QColor(232, 242, 255))
        bg_grad.setColorAt(1.0, QColor(246, 236, 250))
    else:
        bg_grad.setColorAt(0.0, QColor(255, 240, 247))
        bg_grad.setColorAt(1.0, QColor(252, 226, 238))
    p.fillRect(0, 0, width, height, bg_grad)

    # 2. 主卡片容器
    card_r = QRectF(24, 22, width - 48, height - 44)
    card_bg = QColor(*pal["card"], 236 if dark else 248)
    border_c = QColor(*pal["border"], 190)
    p.setPen(QPen(border_c, 1.5))
    p.setBrush(card_bg)
    p.drawRoundedRect(card_r, 18, 18)

    ink = QColor(*pal["ink"])
    muted = QColor(*pal["muted"])
    accent = QColor(*pal["accent"])
    box_bg = QColor(*pal["box"], 220 if dark else 240)
    bar_bg = QColor(*pal["bar_bg"])

    # 3. 顶部标题与日期周期胶囊
    x0 = 46
    y = 48
    p.setFont(_font(22, bold=True))
    p.setPen(ink)
    p.drawText(QRectF(x0, y, 420, 30), Qt.AlignLeft | Qt.AlignVCenter, "Claude Pet · AI 用量报告")

    pill_text = f"{range_title(range_key)} · {datetime.date.today().isoformat()}"
    pill_r = QRectF(width - 46 - 210, y + 2, 210, 26)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 42))
    p.drawRoundedRect(pill_r, 13, 13)
    p.setFont(_font(12, bold=True))
    p.setPen(accent)
    p.drawText(pill_r, Qt.AlignCenter, pill_text)

    # 4. 四项核心 KPI 卡片
    kpis = uni.get("kpis") or {}
    total_tok = int(kpis.get("tokens") or 0)
    ch_pct = _pct_val(kpis.get("cache_hit")) if kpis.get("cache_hit") is not None else None
    kpi_items = (
        ("总 TOKENS", fmt_tokens(total_tok)),
        ("估算费用", fmt_money(float(kpis.get("cost") or 0.0))),
        ("缓存命中率", f"{ch_pct:.1f}%" if ch_pct is not None else "—"),
        ("活跃 / 连续", f"{int(kpis.get('active_days') or 0)}天 · 连{int(kpis.get('streak') or 0)}天"),
    )
    y = 94
    gap = 12
    inner_w = width - 92
    cw = (inner_w - gap * 3) / 4.0
    for idx, (cap, val) in enumerate(kpi_items):
        rx = x0 + idx * (cw + gap)
        kr = QRectF(rx, y, cw, 70)
        p.setPen(QPen(QColor(border_c.red(), border_c.green(), border_c.blue(), 110), 1))
        p.setBrush(box_bg)
        p.drawRoundedRect(kr, 12, 12)
        p.setFont(_font(20, bold=True))
        p.setPen(accent if idx == 0 else ink)
        p.drawText(QRectF(rx + 12, y + 10, cw - 24, 30), Qt.AlignLeft | Qt.AlignVCenter, val)
        p.setFont(_font(11))
        p.setPen(muted)
        p.drawText(QRectF(rx + 12, y + 42, cw - 24, 20), Qt.AlignLeft | Qt.AlignVCenter, cap)

    # 5. 各平台用量占比条（最多展示前 5 个平台）
    y = 186
    p.setFont(_font(14, bold=True))
    p.setPen(ink)
    p.drawText(QRectF(x0, y, 300, 22), Qt.AlignLeft | Qt.AlignVCenter, "按平台用量分布")
    y += 28

    secs = list(uni.get("platform_sections") or [])[:5]
    if not secs:
        p.setFont(_font(13))
        p.setPen(muted)
        p.drawText(QRectF(x0, y + 10, inner_w, 30), Qt.AlignLeft | Qt.AlignVCenter, "当前周期暂无用量记录")
        y += 140
    else:
        from . import brand_icons
        max_tok = max([int(s.get("tokens") or 0) for s in secs] + [1])
        for s in secs:
            name = str(s.get("name") or s.get("id") or "")
            tok = int(s.get("tokens") or 0)
            cost = float(s.get("cost") or 0.0)
            pct = _pct_val(s.get("share") if s.get("share") is not None else s.get("pct"), tok, total_tok)
            rgb = s.get("rgb") or provider_rgb(s.get("kind") or s.get("id"))
            bar_c = QColor(*rgb)

            brand_icons.paint_brand_icon(p, s.get("kind") or s.get("id") or "", QRectF(x0, y + 2, 16, 16), name=name)
            p.setFont(_font(13, bold=True))
            p.setPen(ink)
            p.drawText(QRectF(x0 + 22, y, 200, 20), Qt.AlignLeft | Qt.AlignVCenter, name)

            if tok > 0:
                cost_part = f" · {fmt_money(cost)}" if cost > 0 else ""
                right_txt = f"{fmt_tokens(tok)}{cost_part} ({pct:.1f}%)"
            else:
                right_txt = s.get("note") or "已接入"
            p.setFont(_font(12))
            p.setPen(muted)
            p.drawText(QRectF(x0 + 220, y, inner_w - 220, 20), Qt.AlignRight | Qt.AlignVCenter, right_txt)

            br = QRectF(x0, y + 23, inner_w, 8)
            p.setPen(Qt.NoPen)
            p.setBrush(bar_bg)
            p.drawRoundedRect(br, 4, 4)
            frac = (tok / max_tok) if tok > 0 else 0.0
            if frac > 0.005:
                p.setBrush(bar_c)
                p.drawRoundedRect(QRectF(x0, y + 23, max(10.0, inner_w * frac), 8), 4, 4)
            y += 38

    # 6. Top 3 模型胶囊
    models = list(uni.get("models") or [])[:3]
    my = height - 104
    if models:
        p.setFont(_font(12, bold=True))
        p.setPen(muted)
        p.drawText(QRectF(x0, my - 22, 200, 18), Qt.AlignLeft | Qt.AlignVCenter, "热门模型 TOP 3")
        mw = (inner_w - 16) / 3.0
        for idx, m in enumerate(models):
            mr = QRectF(x0 + idx * (mw + 8), my, mw, 32)
            p.setPen(QPen(QColor(border_c.red(), border_c.green(), border_c.blue(), 110), 1))
            p.setBrush(box_bg)
            p.drawRoundedRect(mr, 9, 9)
            mname = str(m.get("name") or "")
            if len(mname) > 18:
                mname = mname[:17] + "…"
            p.setFont(_font(11, bold=True))
            p.setPen(ink)
            p.drawText(QRectF(mr.x() + 10, mr.y(), mw - 72, 32), Qt.AlignLeft | Qt.AlignVCenter, mname)
            p.setFont(_font(11))
            p.setPen(accent)
            p.drawText(QRectF(mr.x() + mw - 66, mr.y(), 56, 32), Qt.AlignRight | Qt.AlignVCenter, fmt_tokens(int(m.get("tokens") or 0)))

    # 7. 页脚水印
    p.setFont(_font(11))
    p.setPen(muted)
    p.drawText(
        QRectF(x0, height - 56, inner_w, 22),
        Qt.AlignLeft | Qt.AlignVCenter,
        f"Generated by Claude Pet v{APP_VERSION} · 角色 {pet_name}",
    )
    p.drawText(
        QRectF(x0, height - 56, inner_w, 22),
        Qt.AlignRight | Qt.AlignVCenter,
        "github.com/xShadowMoon/claude-pet",
    )
    p.end()
    return img
