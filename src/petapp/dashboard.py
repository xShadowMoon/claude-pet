# -*- coding: utf-8 -*-
"""统一用量看板（参考 Token Monitor Usage Dashboard）：跨平台聚合 Claude、Codex 与多设备同步记录。

包含两个视图：
- 总览：8 项核心 KPI、跨平台 371 天活跃热力图（Tokens / 费用切换）、按平台 & 按模型可展开明细（含缓存命中拆分）、项目 / 设备 / 会话榜。
- 趋势：堆叠日趋势图（按平台 / 按模型、柱状 / 折线、Tokens / 费用、7天 / 30天 / 90天 / 全部）与同步图例表。
"""

import datetime

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QStackedWidget, QToolTip, QVBoxLayout, QWidget)

from .common import (GOOD, PROVIDER_RGB, fmt_money, fmt_tokens, palette, provider_rgb)
from .sessions import clip
from .unified_stats import MODEL_COLORS, build_unified_stats

FONT_FAMILIES = ["Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI"]


def _lab(text="", role=None, wrap=False):
    w = QLabel(text)
    if role:
        w.setProperty("role", role)
    w.setWordWrap(wrap)
    return w


def _box(name="box"):
    frame = QFrame()
    frame.setObjectName(name)
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(12, 10, 12, 10)
    lay.setSpacing(6)
    return frame, lay


def _clear(lay):
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


class SlimBar(QWidget):
    def __init__(self, height=6):
        super().__init__()
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._frac = 0.0
        self._rgb = GOOD

    def set(self, frac, rgb):
        self._frac = max(0.0, min(1.0, float(frac or 0.0)))
        self._rgb = rgb
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0, 0, self.width(), self.height())
        rad = r.height() / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(*palette()["bar_bg"]))
        p.drawRoundedRect(r, rad, rad)
        if self._frac > 0.002:
            p.setBrush(QColor(*self._rgb))
            p.drawRoundedRect(QRectF(0, 0, max(r.height(), r.width() * self._frac), r.height()), rad, rad)


class UnifiedHeatmap(QWidget):
    """371 天活跃热力图：支持 Tokens / 费用切换、底部月份轴与自适应四套主题色阶。"""

    MONTH_NAMES = ("", "1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月")

    def __init__(self):
        super().__init__()
        self.days = []          # [(date, tokens, cost, claude_tok, codex_tok)]
        self.mode = "tokens"    # "tokens" | "cost"
        self.setFixedHeight(7 * 8 + 20)
        self.setMouseTracking(True)
        self._font = QFont()
        self._font.setFamilies(FONT_FAMILIES)
        self._font.setPixelSize(10)

    def set_days(self, days, mode=None):
        changed = False
        if mode is not None and mode != self.mode:
            self.mode = mode
            changed = True
        if days != self.days:
            self.days = list(days)
            changed = True
        if changed:
            self._sync_height()
            self.update()

    def _layout(self):
        n = len(self.days)
        if not n:
            return 0, 0.0, 0
        try:
            first = datetime.date.fromisoformat(self.days[0][0])
            offset = first.weekday()
        except ValueError:
            offset = 0
        cols = (offset + n + 6) // 7
        cell = min(16.0, max(4.5, (self.width() - 4) / max(1, cols)))
        return offset, cell, cols

    def _sync_height(self):
        _, cell, _ = self._layout()
        if cell:
            h = int(7 * cell + 22)
            if self.minimumHeight() != h or self.maximumHeight() != h:
                self.setFixedHeight(h)
                self.updateGeometry()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync_height()

    def _val(self, row):
        if self.mode == "cost" and len(row) >= 3:
            return float(row[2] or 0.0)
        return float(row[1] or 0.0)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pal = palette()
        offset, cell, _ = self._layout()
        if not self.days or not cell:
            p.setFont(self._font)
            p.setPen(QColor(*pal["muted"]))
            p.drawText(self.rect(), Qt.AlignCenter, "暂无活跃记录")
            return
        vals = [self._val(r) for r in self.days]
        top = max(vals + [1e-6])
        empty_c = QColor(*pal["heat_empty"])
        lo = pal["heat_low"]
        hi = pal["heat_high"]
        month_marks = []
        last_month = None

        for i, row in enumerate(self.days):
            pos = i + offset
            col = pos // 7
            r_idx = pos % 7
            x, y = 2 + col * cell, 2 + r_idx * cell
            v = vals[i]
            if v <= 0:
                c = empty_c
            else:
                k = min(1.0, (v / top) ** 0.5)
                c = QColor(
                    int(lo[0] + (hi[0] - lo[0]) * k),
                    int(lo[1] + (hi[1] - lo[1]) * k),
                    int(lo[2] + (hi[2] - lo[2]) * k),
                )
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(x, y, max(2.0, cell - 2), max(2.0, cell - 2)), 2.2, 2.2)

            if r_idx == 0:
                m = int(row[0][5:7]) if len(row[0]) >= 7 else 0
                if m and m != last_month:
                    if not month_marks or x - month_marks[-1][0] >= 28:
                        month_marks.append((x, self.MONTH_NAMES[m]))
                    last_month = m

        p.setFont(self._font)
        p.setPen(QColor(*pal["muted"]))
        my = 7 * cell + 4
        for mx, mlabel in month_marks:
            p.drawText(QRectF(mx, my, 32, 14), Qt.AlignLeft | Qt.AlignVCenter, mlabel)

    def mouseMoveEvent(self, e):
        offset, cell, _ = self._layout()
        if not cell:
            return
        col = int((e.position().x() - 2) // cell)
        row = int((e.position().y() - 2) // cell)
        i = col * 7 + row - offset
        if 0 <= row < 7 and 0 <= i < len(self.days):
            item = self.days[i]
            d = item[0]
            tok = int(item[1] or 0)
            cost = float(item[2] or 0.0) if len(item) >= 3 else 0.0
            bits = [f"{d}", f"{fmt_tokens(tok)} tok"]
            if cost > 0:
                bits.append(fmt_money(cost))
            if len(item) >= 5 and (item[3] > 0 and item[4] > 0):
                bits.append(f"Claude {fmt_tokens(item[3])} · Codex {fmt_tokens(item[4])}")
            QToolTip.showText(e.globalPosition().toPoint(), " · ".join(bits), self)


class StackedTrendChart(QWidget):
    """堆叠日趋势图（参考 Token Monitor Trends）：支持柱状 / 折线、Y 轴刻度线与逐系列悬浮提示。"""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(188)
        self.setMouseTracking(True)
        self._series = []       # [(date, [(name, val, rgb), ...], total)]
        self._mode = "bars"     # "bars" | "line"
        self._fmt = fmt_tokens
        self._font = QFont()
        self._font.setFamilies(FONT_FAMILIES)
        self._font.setPixelSize(10)

    def set_data(self, series, mode="bars", formatter=fmt_tokens):
        self._series = list(series or [])
        self._mode = mode if mode in ("bars", "line") else "bars"
        self._fmt = formatter
        self.update()

    def _plot(self):
        return QRectF(44, 12, max(20, self.width() - 52), max(20, self.height() - 34))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setFont(self._font)
        pal = palette()
        n = len(self._series)
        vmax = max((item[2] for item in self._series), default=0.0)
        if not n or vmax <= 0:
            p.setPen(QColor(*pal["muted"]))
            p.drawText(self.rect(), Qt.AlignCenter, "该时段暂无趋势数据")
            return

        plot = self._plot()
        # Y 轴 4 档参考线
        grid_c = QColor(*pal["grid_line"])
        muted_c = QColor(*pal["muted"])
        for step in range(5):
            frac = step / 4.0
            y = plot.bottom() - plot.height() * frac
            p.setPen(QPen(grid_c, 1))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(muted_c)
            val_txt = "0" if step == 0 else self._fmt(vmax * frac)
            p.drawText(QRectF(0, y - 7, plot.left() - 6, 14), Qt.AlignRight | Qt.AlignVCenter, val_txt)

        slot = plot.width() / n
        if self._mode == "bars":
            bw = max(2.0, min(22.0, slot * 0.66))
            p.setPen(Qt.NoPen)
            for i, (_date, parts, total) in enumerate(self._series):
                if total <= 0:
                    continue
                x = plot.x() + i * slot + (slot - bw) / 2
                cur_y = plot.bottom()
                total_h = max(2.0, plot.height() * (total / vmax))
                clip_rect = QRectF(x, plot.bottom() - total_h, bw, total_h)
                clip_path = QPainterPath()
                rad = min(3.0, bw / 2, total_h / 2)
                clip_path.addRoundedRect(clip_rect, rad, rad)
                p.save()
                p.setClipPath(clip_path)
                for _name, val, rgb in parts:
                    if val <= 0:
                        continue
                    sh = total_h * (val / total)
                    p.setBrush(QColor(*rgb))
                    p.drawRect(QRectF(x, cur_y - sh, bw, sh + 0.5))
                    cur_y -= sh
                p.restore()
        else:
            # 折线 + 半透明面积渐变
            pts = []
            for i, (_d, _parts, total) in enumerate(self._series):
                cx = plot.x() + i * slot + slot / 2
                cy = plot.bottom() - plot.height() * (total / vmax)
                pts.append(QPointF(cx, cy))
            if len(pts) >= 2:
                line_path = QPainterPath(pts[0])
                for pt in pts[1:]:
                    line_path.lineTo(pt)
                area = QPainterPath(line_path)
                area.lineTo(pts[-1].x(), plot.bottom())
                area.lineTo(pts[0].x(), plot.bottom())
                area.closeSubpath()
                accent = pal["accent"]
                grad = QLinearGradient(plot.topLeft(), plot.bottomLeft())
                grad.setColorAt(0.0, QColor(accent[0], accent[1], accent[2], 96))
                grad.setColorAt(1.0, QColor(accent[0], accent[1], accent[2], 6))
                p.setPen(Qt.NoPen)
                p.setBrush(grad)
                p.drawPath(area)
                p.setPen(QPen(QColor(*accent), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.setBrush(Qt.NoBrush)
                p.drawPath(line_path)
            if len(pts) <= 35:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(*pal["accent"]))
                for pt in pts:
                    p.drawEllipse(pt, 2.5, 2.5)

        # X 轴日期刻度（最多 6 个避免重叠）
        p.setPen(muted_c)
        step_x = max(1, (n - 1) // 5) if n > 6 else 1
        tick_idxs = list(range(0, n, step_x))
        if (n - 1) not in tick_idxs and (n - 1 - tick_idxs[-1]) >= max(1, step_x // 2):
            tick_idxs.append(n - 1)
        for i in tick_idxs:
            cx = plot.x() + i * slot + slot / 2
            lbl = self._series[i][0][5:].replace("-", "/")
            p.drawText(QRectF(cx - 24, plot.bottom() + 4, 48, 14), Qt.AlignCenter, lbl)

    def mouseMoveEvent(self, e):
        n = len(self._series)
        if not n:
            return
        plot = self._plot()
        if not plot.contains(e.position()):
            return
        i = int((e.position().x() - plot.x()) // (plot.width() / n))
        if 0 <= i < n:
            d, parts, total = self._series[i]
            lines = [f"{d}  总计 {self._fmt(total)}"]
            for name, val, _rgb in parts[:6]:
                if val > 0:
                    pct = (val / total * 100) if total > 0 else 0.0
                    lines.append(f"  {name}: {self._fmt(val)} ({pct:.0f}%)")
            QToolTip.showText(e.globalPosition().toPoint(), "\n".join(lines), self)


class ExpandableBreakdownRow(QFrame):
    """可点开查看缓存命中 / 输入输出拆分的一行分布（参考 Token Monitor Tools View）。"""

    def __init__(self, icon, name, color, tokens, share, cost=0.0, detail_rows=None):
        super().__init__()
        self.setObjectName("row")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)
        self._has_detail = bool(detail_rows)
        self._expanded = False
        if self._has_detail:
            self.setCursor(Qt.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(6)
        dot = QLabel(icon or "●")
        dot.setStyleSheet("color: rgb(%d, %d, %d); font-weight: 700;" % tuple(color))
        top.addWidget(dot)
        self.name_lab = _lab(clip(name, 24), "h")
        self.name_lab.setMinimumHeight(18)
        top.addWidget(self.name_lab, 1)

        right = f"{fmt_tokens(tokens)}  {share * 100:.1f}%"
        if cost > 0:
            right += f"  {fmt_money(cost)}"
        rlab = _lab(right, "sub")
        rlab.setMinimumHeight(18)
        top.addWidget(rlab)
        self.chev = _lab("▸" if self._has_detail else "", "tiny")
        if self._has_detail:
            top.addWidget(self.chev)
        lay.addLayout(top)

        bar = SlimBar(5)
        bar.set(share, color)
        lay.addWidget(bar)

        self.detail_wrap = QWidget()
        self.detail_wrap.setAutoFillBackground(False)
        dl = QVBoxLayout(self.detail_wrap)
        dl.setContentsMargins(12, 3, 2, 1)
        dl.setSpacing(2)
        for label, val in (detail_rows or []):
            r = QHBoxLayout()
            r.setContentsMargins(0, 0, 0, 0)
            r.addWidget(_lab(label, "tiny"))
            r.addStretch(1)
            r.addWidget(_lab(val, "tiny"))
            dl.addLayout(r)
        self.detail_wrap.hide()
        lay.addWidget(self.detail_wrap)

    def mousePressEvent(self, event):
        if self._has_detail and event.button() == Qt.LeftButton:
            self._expanded = not self._expanded
            self.detail_wrap.setVisible(self._expanded)
            self.chev.setText("▾" if self._expanded else "▸")
            self.updateGeometry()
            p = self.parentWidget()
            while p is not None:
                if hasattr(p, "sync_width"):
                    p.sync_width()
                    break
                p = p.parentWidget()
            event.accept()
            return
        super().mousePressEvent(event)


class PlatformSectionCard(QFrame):
    """单个 AI 平台的独立整合区块：顶部平台标识 + 实时额度/余额 + 可展开 Token/缓存行 + 紧凑无杂条分组明细。"""

    def __init__(self, sec, wide=False, privacy=False, usd_cny=0.0):
        super().__init__()
        self.setObjectName("box")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(7)

        color = tuple(sec.get("color") or GOOD)
        # ---- 1. 区块标题行：图标 + 平台名 + 实时额度/余额徽章 ----
        head = QHBoxLayout()
        head.setSpacing(6)
        from . import brand_icons
        ico = QLabel()
        ico.setFixedSize(16, 16)
        ico.setPixmap(brand_icons.brand_pixmap(sec.get("kind") or sec.get("id") or "", 16, name=sec.get("name") or ""))
        head.addWidget(ico)
        head.addWidget(_lab(str(sec.get("name") or sec.get("id") or ""), "h"))
        head.addStretch(1)

        from .providers import win_value_text
        wins = sec.get("quota_windows") or []
        q_err = str(sec.get("quota_error") or "")
        q_ekind = str(sec.get("quota_error_kind") or "")
        if wins:
            badges = []
            for w in wins[:2]:
                lb = (w.get("label") or "").replace(" · 全部模型", "").strip()
                val = win_value_text(w)
                badges.append(f"{lb} {val}".strip() if lb and lb != "余额" else val)
            blab = _lab(" · ".join(badges), "chip")
            head.addWidget(blab)
        elif q_err:
            role = "warn" if q_ekind in ("key", "nokey", "login", "expired", "verify") else "tiny"
            head.addWidget(_lab(q_err, role))
        lay.addLayout(head)

        # ---- 2. 实时额度 / 余额明细行（仅无 Token 账单或窗口多于 2 个时补充展开，避免与右上角胶囊重复） ----
        if wins and (sec.get("tokens", 0) <= 0 or len(wins) > 2):
            import time as _time
            from .common import fmt_hm
            now = _time.time()
            q_grid = QGridLayout()
            q_grid.setContentsMargins(2, 0, 2, 0)
            q_grid.setHorizontalSpacing(12)
            q_grid.setVerticalSpacing(4)
            cols = 2 if (wide and len(wins) >= 2) else 1
            for idx, w in enumerate(wins[:4]):
                row = QHBoxLayout()
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(6)
                lb = (w.get("label") or "额度").replace(" · 全部模型", "").strip()
                row.addWidget(_lab(lb, "sub"))
                row.addStretch(1)
                val_bits = [win_value_text(w)]
                if w.get("resets_at") and w["resets_at"] > now:
                    val_bits.append(f"⏱ {fmt_hm(w['resets_at'] - now)}")
                if w.get("detail"):
                    val_bits.append(str(w["detail"]))
                row.addWidget(_lab(" · ".join(val_bits), "tiny"))
                wrap = QWidget()
                wrap.setAutoFillBackground(False)
                wrap.setLayout(row)
                q_grid.addWidget(wrap, idx // cols, idx % cols)
            lay.addLayout(q_grid)

        # ---- 3. Token 与缓存汇总（单条可展开，不再满屏杂乱进度条） ----
        tok = int(sec.get("tokens") or 0)
        cost = float(sec.get("cost") or 0.0)
        if tok > 0 or cost > 0:
            detail = []
            if sec.get("cache_hit") is not None:
                hit_pct = sec["cache_hit"] * 100
                detail.append((f"输入 · 缓存命中 ({hit_pct:.0f}%)", fmt_tokens(sec.get("cr", 0))))
                detail.append((f"输入 · 未命中 ({max(0.0, 100 - hit_pct):.0f}%)", fmt_tokens(sec.get("in", 0))))
            elif sec.get("in") or sec.get("out"):
                detail.append(("输入", fmt_tokens(sec.get("in", 0))))
            if sec.get("cw"):
                detail.append(("缓存写入", fmt_tokens(sec["cw"])))
            if sec.get("out"):
                detail.append(("输出", fmt_tokens(sec["out"])))
            if sec.get("reasoning"):
                detail.append(("思考输出", fmt_tokens(sec["reasoning"])))
            if sec.get("msgs"):
                detail.append(("响应数", f"{sec['msgs']:,}"))
            if usd_cny > 0 and cost > 0:
                cny = cost * usd_cny
                detail.append(("折合人民币", f"¥{cny:,.0f}" if cny >= 100 else f"¥{cny:.1f}"))
            ns = int(sec.get("nsessions") or 0)
            if wide:
                sum_title = f"用量汇总（{ns} 会话）" if ns else "用量汇总"
            else:
                sum_title = f"{ns} 会话" if ns else "用量汇总"
            lay.addWidget(ExpandableBreakdownRow(
                sec["icon"], sum_title, color, tok, sec.get("share", 0.0), cost, detail_rows=detail
            ))

        # ---- 4. 该平台专属子明细（清爽文字列表：模型 / 项目 / 设备 / 高耗会话） ----
        blocks = []
        models = sec.get("models") or []
        if models:
            items = []
            for idx, m in enumerate(models[:5]):
                mc = tuple(m.get("color") or MODEL_COLORS[idx % len(MODEL_COLORS)])
                rtxt = f"{fmt_tokens(m['tokens'])}  {m.get('share', 0.0) * 100:.0f}%"
                if m.get("cost", 0) > 0:
                    rtxt += f"  {fmt_money(m['cost'])}"
                items.append((mc, clip(m["name"], 22), rtxt))
            blocks.append(("主力模型", items))

        projects = sec.get("projects") or []
        if projects:
            items = []
            for idx, pr in enumerate(projects[:5]):
                pname = f"项目 {idx + 1}" if privacy else clip(pr["name"], 22)
                pc = MODEL_COLORS[(idx + 2) % len(MODEL_COLORS)]
                rtxt = f"{fmt_tokens(pr['tokens'])}  {pr.get('share', 0.0) * 100:.0f}%"
                if pr.get("cost", 0) > 0:
                    rtxt += f"  {fmt_money(pr['cost'])}"
                items.append((pc, pname, rtxt))
            blocks.append(("高频项目", items))

        devices = sec.get("devices") or []
        if len(devices) > 1:
            items = []
            for idx, d in enumerate(devices[:4]):
                tag = "本机" if d.get("is_local") else ("在线" if d.get("online") else "离线")
                dc = MODEL_COLORS[idx % len(MODEL_COLORS)]
                rtxt = f"{fmt_tokens(d['tokens'])}  {d.get('share', 0.0) * 100:.0f}%"
                if d.get("cost", 0) > 0:
                    rtxt += f"  {fmt_money(d['cost'])}"
                items.append((dc, f"{clip(d['name'], 16)} · {tag}", rtxt))
            blocks.append(("多设备分布", items))

        sessions = sec.get("sessions") or []
        if sessions:
            items = []
            for idx, s in enumerate(sessions[:4]):
                stitle = f"会话 {idx + 1}" if privacy else clip(s["title"], 22)
                rtxt = fmt_tokens(s["tokens"])
                if s.get("cost", 0) > 0:
                    rtxt += f"  {fmt_money(s['cost'])}"
                items.append((color, stitle, rtxt))
            blocks.append(("高耗会话", items))

        if blocks:
            sub_grid = QGridLayout()
            sub_grid.setContentsMargins(2, 2, 2, 0)
            sub_grid.setHorizontalSpacing(14)
            sub_grid.setVerticalSpacing(8)
            cols = 2 if (wide and len(blocks) >= 2) else 1
            for b_idx, (title, items) in enumerate(blocks):
                col_w = QWidget()
                col_w.setAutoFillBackground(False)
                col_l = QVBoxLayout(col_w)
                col_l.setContentsMargins(0, 0, 0, 0)
                col_l.setSpacing(3)
                col_l.addWidget(_lab(title, "tiny"))
                for dot_rgb, name_txt, val_txt in items:
                    r = QHBoxLayout()
                    r.setContentsMargins(0, 0, 0, 0)
                    r.setSpacing(5)
                    dot = QLabel("●")
                    dot.setStyleSheet("color: rgb(%d, %d, %d); font-size: 9px;" % tuple(dot_rgb))
                    r.addWidget(dot)
                    r.addWidget(_lab(name_txt, "sub"), 1)
                    r.addWidget(_lab(val_txt, "tiny"))
                    col_l.addLayout(r)
                col_l.addStretch(1)
                sub_grid.addWidget(col_w, b_idx // cols, b_idx % cols)
            for c in range(cols):
                sub_grid.setColumnStretch(c, 1)
            lay.addLayout(sub_grid)

        # ---- 5. 简洁说明（例如仅实时额度/余额监控的平台） ----
        note = str(sec.get("note") or "")
        if note:
            lay.addWidget(_lab(note, "tiny", wrap=True))


class UnifiedStatsPage(QWidget):
    """跨平台统一统计看板：顶部总览 + 按平台独立整合区块（Claude / Codex / Gemini / DeepSeek / 自定义 / 外部 Agent）。"""

    PERIODS = (("r1", "今日"), ("r7", "7天"), ("r30", "30天"), ("rmonth", "本月"), ("rall", "全部"))
    TREND_RANGES = ((7, "7天"), (30, "30天"), (90, "90天"), (0, "全部"))

    def __init__(self, hub, pet):
        super().__init__()
        self.hub = hub
        self.pet = pet
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._wide = False
        self._view = "overview"         # "overview" | "trends"
        self._period = "r30"
        self._heat_mode = "tokens"      # "tokens" | "cost"
        self._trend_group = "tool"      # "tool" | "model"
        self._trend_mode = "bars"       # "bars" | "line"
        self._trend_metric = "tokens"   # "tokens" | "cost"
        self._trend_days = 30
        self._sig = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # ---- 顶栏：总览 / 趋势 切换 + 时段胶囊 ----
        top_bar = QHBoxLayout()
        top_bar.setSpacing(4)
        self.view_group = QButtonGroup(self)
        for i, (vk, vl) in enumerate((("overview", "总览"), ("trends", "趋势"))):
            b = QPushButton(vl)
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.setCursor(Qt.PointingHandCursor)
            self.view_group.addButton(b, i)
            top_bar.addWidget(b)
        self.view_group.idClicked.connect(self._pick_view)
        top_bar.addStretch(1)

        self.period_wrap = QWidget()
        self.period_wrap.setAutoFillBackground(False)
        pl = QHBoxLayout(self.period_wrap)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(2)
        self.period_group = QButtonGroup(self)
        for i, (pk, plab) in enumerate(self.PERIODS):
            b = QPushButton(plab)
            b.setObjectName("navPill")
            b.setCheckable(True)
            b.setChecked(pk == self._period)
            b.setCursor(Qt.PointingHandCursor)
            self.period_group.addButton(b, i)
            pl.addWidget(b)
        self.period_group.idClicked.connect(self._pick_period)
        top_bar.addWidget(self.period_wrap)
        root.addLayout(top_bar)

        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        root.addWidget(self.stack, 1)

        # ==================== 视图 1：总览（精简全局汇总 + 按平台分块整合） ====================
        ov = QWidget()
        ov.setAutoFillBackground(False)
        ov.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        ov_lay = QVBoxLayout(ov)
        ov_lay.setContentsMargins(0, 0, 0, 0)
        ov_lay.setSpacing(8)

        # 1. 精简全局 4 指标摘要条（宽屏 4 列 / 窄屏 2×2）+ 1 行辅助摘要
        self.kpi_box, kb = _box()
        self.kpi_grid = QGridLayout()
        self.kpi_grid.setContentsMargins(0, 0, 0, 0)
        self.kpi_grid.setHorizontalSpacing(10)
        self.kpi_grid.setVerticalSpacing(6)
        self.kpi_cells = []
        self._kpi_meta = (
            ("tokens", "总 TOKENS"),
            ("cost", "估算费用"),
            ("cache_hit", "缓存命中"),
            ("streak", "活跃 · 连续"),
        )
        for key, label in self._kpi_meta:
            cell = QWidget()
            cell.setAutoFillBackground(False)
            cl = QVBoxLayout(cell)
            cl.setContentsMargins(2, 1, 2, 1)
            cl.setSpacing(1)
            val = _lab("—", "mid")
            cap = _lab(label, "tiny")
            cl.addWidget(val)
            cl.addWidget(cap)
            self.kpi_cells.append((key, cell, val, cap))
        kb.addLayout(self.kpi_grid)
        self.kpi_sub_lab = _lab("", "tiny", wrap=True)
        kb.addWidget(self.kpi_sub_lab)

        exp_row = QHBoxLayout()
        exp_row.setContentsMargins(0, 2, 0, 0)
        exp_row.setSpacing(5)
        self.export_msg_lab = _lab("", "tiny")
        exp_row.addWidget(self.export_msg_lab, 1)
        self.export_csv_btn = QPushButton("CSV")
        self.export_csv_btn.setObjectName("miniPill")
        self.export_csv_btn.setCursor(Qt.PointingHandCursor)
        self.export_csv_btn.setToolTip("导出当前周期统计为 Excel 友好的 CSV 账单")
        self.export_csv_btn.clicked.connect(self._export_csv)
        exp_row.addWidget(self.export_csv_btn)
        self.export_json_btn = QPushButton("JSON")
        self.export_json_btn.setObjectName("miniPill")
        self.export_json_btn.setCursor(Qt.PointingHandCursor)
        self.export_json_btn.setToolTip("导出当前周期统计为结构化 JSON")
        self.export_json_btn.clicked.connect(self._export_json)
        exp_row.addWidget(self.export_json_btn)
        self.export_png_btn = QPushButton("🖼 分享卡片")
        self.export_png_btn.setObjectName("miniPill")
        self.export_png_btn.setCursor(Qt.PointingHandCursor)
        self.export_png_btn.setToolTip("生成精美主题适配 PNG 账单卡片，同时复制到剪贴板")
        self.export_png_btn.clicked.connect(self._export_share_card)
        exp_row.addWidget(self.export_png_btn)
        kb.addLayout(exp_row)
        ov_lay.addWidget(self.kpi_box)

        # 2. 活跃热力图（Tokens / 费用 切换）
        self.heat_box, hb = _box()
        hh = QHBoxLayout()
        hh.setSpacing(6)
        self.heat_title = _lab("活跃热力图", "h")
        hh.addWidget(self.heat_title)
        hh.addStretch(1)
        self.heat_tok_btn = QPushButton("Tokens")
        self.heat_tok_btn.setObjectName("navPill")
        self.heat_tok_btn.setCheckable(True)
        self.heat_tok_btn.setChecked(True)
        self.heat_tok_btn.setCursor(Qt.PointingHandCursor)
        self.heat_cost_btn = QPushButton("费用")
        self.heat_cost_btn.setObjectName("navPill")
        self.heat_cost_btn.setCheckable(True)
        self.heat_cost_btn.setCursor(Qt.PointingHandCursor)
        self.heat_grp = QButtonGroup(self)
        self.heat_grp.addButton(self.heat_tok_btn, 0)
        self.heat_grp.addButton(self.heat_cost_btn, 1)
        self.heat_grp.idClicked.connect(self._pick_heat_mode)
        hh.addWidget(self.heat_tok_btn)
        hh.addWidget(self.heat_cost_btn)
        hb.addLayout(hh)
        self.heatmap = UnifiedHeatmap()
        hb.addWidget(self.heatmap)
        ov_lay.addWidget(self.heat_box)

        # 3. 按平台独立整合区块容器（保留 tool_box 名称兼容测试）
        self.tool_box = QWidget()
        self.tool_box.setAutoFillBackground(False)
        self.tool_box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.tool_lay = QVBoxLayout(self.tool_box)
        self.tool_lay.setContentsMargins(0, 0, 0, 0)
        self.tool_lay.setSpacing(8)
        ov_lay.addWidget(self.tool_box)
        ov_lay.addStretch(1)
        self.stack.addWidget(ov)

        # ==================== 视图 2：趋势 ====================
        tr = QWidget()
        tr.setAutoFillBackground(False)
        tr.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        tr_lay = QVBoxLayout(tr)
        tr_lay.setContentsMargins(0, 0, 0, 0)
        tr_lay.setSpacing(8)

        ctrl_box, cb = _box()
        ctrl1 = QHBoxLayout()
        ctrl1.setSpacing(4)
        self.tg_group = QButtonGroup(self)
        for i, (k, lb) in enumerate((("tool", "按平台"), ("model", "按模型"))):
            b = QPushButton(lb)
            b.setObjectName("navPill")
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.setCursor(Qt.PointingHandCursor)
            self.tg_group.addButton(b, i)
            ctrl1.addWidget(b)
        self.tg_group.idClicked.connect(lambda i: self._set_trend(group=("tool", "model")[i]))

        ctrl1.addSpacing(4)
        self.tm_group = QButtonGroup(self)
        for i, (k, lb) in enumerate((("bars", "柱状"), ("line", "折线"))):
            b = QPushButton(lb)
            b.setObjectName("navPill")
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.setCursor(Qt.PointingHandCursor)
            self.tm_group.addButton(b, i)
            ctrl1.addWidget(b)
        self.tm_group.idClicked.connect(lambda i: self._set_trend(mode=("bars", "line")[i]))

        ctrl1.addSpacing(4)
        self.tmet_group = QButtonGroup(self)
        for i, (k, lb) in enumerate((("tokens", "Tokens"), ("cost", "费用"))):
            b = QPushButton(lb)
            b.setObjectName("navPill")
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.setCursor(Qt.PointingHandCursor)
            self.tmet_group.addButton(b, i)
            ctrl1.addWidget(b)
        self.tmet_group.idClicked.connect(lambda i: self._set_trend(metric=("tokens", "cost")[i]))
        ctrl1.addStretch(1)
        cb.addLayout(ctrl1)

        ctrl2 = QHBoxLayout()
        ctrl2.setSpacing(4)
        self.tr_group = QButtonGroup(self)
        for i, (days, lb) in enumerate(self.TREND_RANGES):
            b = QPushButton(lb)
            b.setObjectName("navPill")
            b.setCheckable(True)
            b.setChecked(days == self._trend_days)
            b.setCursor(Qt.PointingHandCursor)
            self.tr_group.addButton(b, i)
            ctrl2.addWidget(b)
        self.tr_group.idClicked.connect(lambda i: self._set_trend(days=self.TREND_RANGES[i][0]))
        ctrl2.addStretch(1)
        self.trend_sum_lab = _lab("", "sub")
        ctrl2.addWidget(self.trend_sum_lab)
        cb.addLayout(ctrl2)
        tr_lay.addWidget(ctrl_box)

        chart_box, chb = _box()
        self.trend_chart = StackedTrendChart()
        chb.addWidget(self.trend_chart)
        tr_lay.addWidget(chart_box)

        self.legend_box, self.legend_lay = _box()
        tr_lay.addWidget(self.legend_box)
        tr_lay.addStretch(1)
        self.stack.addWidget(tr)

        self._reflow_grids()

    def set_wide(self, wide):
        w = bool(wide)
        if w != self._wide:
            self._wide = w
            self._reflow_grids()
            self._sig = None
            self.refresh()

    def _reflow_grids(self):
        cols = 4 if self._wide else 2
        for idx, (_k, cell, _v, _c) in enumerate(self.kpi_cells):
            self.kpi_grid.addWidget(cell, idx // cols, idx % cols)

    def _pick_view(self, idx):
        self._view = "trends" if idx == 1 else "overview"
        self.stack.setCurrentIndex(idx)
        self.period_wrap.setVisible(idx == 0)
        self._sig = None
        self.refresh()

    def _pick_period(self, idx):
        self._period = self.PERIODS[idx][0]
        self._sig = None
        self.refresh()

    def _pick_heat_mode(self, idx):
        self._heat_mode = "cost" if idx == 1 else "tokens"
        self._sig = None
        self.refresh()

    def _set_trend(self, group=None, mode=None, metric=None, days=None):
        if group is not None:
            self._trend_group = group
        if mode is not None:
            self._trend_mode = mode
        if metric is not None:
            self._trend_metric = metric
        if days is not None:
            self._trend_days = days
        self._sig = None
        self.refresh()

    def _snapshot(self):
        from .agent_stats import load_webhook_usage
        c_loc = getattr(self.hub, "local", None) if self.hub is not None else None
        codex = getattr(self.pet, "codex", None)
        x_loc = getattr(codex, "local", None) if codex is not None else None
        g_loc = getattr(self.pet, "gemini_local", None)
        la_map = getattr(self.pet, "local_agents", None)
        sync_store = getattr(self.pet, "sync_store", None)
        provs = getattr(self.pet, "providers", None)
        wh = getattr(self.pet, "webhook_usage", None)
        if wh is None:
            wh = load_webhook_usage()
        return build_unified_stats(
            claude_local=c_loc,
            codex_local=x_loc,
            sync_store=sync_store,
            range_key=self._period,
            trend_days=self._trend_days,
            providers=provs,
            gemini_local=g_loc,
            webhook_usage=wh,
            local_agents=la_map,
        )

    def _prov_sig(self):
        provs = getattr(self.pet, "providers", None) or {}
        out = []
        for pid, p in provs.items():
            try:
                st = p.state()
            except Exception:
                continue
            wins = tuple((w.get("label"), w.get("used"), w.get("balance"), w.get("unit")) for w in (st.get("windows") or [])[:2])
            out.append((pid, st.get("error_kind"), st.get("error"), wins))
        return tuple(out)

    def refresh(self):
        c_at = (getattr(self.hub, "local", None) or {}).get("at")
        x_at = (getattr(getattr(self.pet, "codex", None), "local", None) or {}).get("at")
        g_at = (getattr(self.pet, "gemini_local", None) or {}).get("at")
        la_map = getattr(self.pet, "local_agents", None) or {}
        la_at = tuple((k, (v or {}).get("at")) for k, v in sorted(la_map.items()) if isinstance(v, dict))
        wh_at = getattr(self.pet, "_webhook_usage_at", None)
        privacy = bool(getattr(self.pet, "privacy", False))
        sig = (
            c_at, x_at, g_at, la_at, wh_at, self._prov_sig(), privacy, self._wide, self._view, self._period,
            self._heat_mode, self._trend_group, self._trend_mode, self._trend_metric, self._trend_days,
        )
        if sig == self._sig:
            return
        self._sig = sig

        data = self._snapshot()
        if self._view == "overview":
            self._render_overview(data, privacy)
        else:
            self._render_trends(data)
        self._sync_scroll()

    def _sync_scroll(self):
        p = self.parentWidget()
        while p is not None:
            if hasattr(p, "sync_width"):
                p.sync_width()
                break
            p = p.parentWidget()

    def _render_overview(self, data, privacy):
        k = data["kpis"]
        rate = 0.0
        st = getattr(self.pet, "settings", None)
        if st is not None:
            try:
                rate = float(st.value("usd_cny", 0) or 0)
            except (TypeError, ValueError):
                rate = 0.0

        cost_txt = fmt_money(k["cost"]) if k["cost"] > 0 else "—"
        if rate > 0 and k["cost"] > 0:
            cny = k["cost"] * rate
            cost_txt += f" · ¥{cny:,.0f}" if cny >= 100 else f" · ¥{cny:.1f}"

        peak_d, peak_t, _peak_c = k["peak_day"]
        top_m, _top_t, _top_sh = k["top_model"]
        vals = {
            "tokens": fmt_tokens(k["tokens"]),
            "cost": cost_txt,
            "cache_hit": f"{k['cache_hit'] * 100:.0f}%" if k["cache_hit"] is not None else "—",
            "streak": f"{k['active_days']}天 · 连{k['streak']}天",
        }
        for key, _cell, val_lab, _cap in self.kpi_cells:
            val_lab.setText(vals.get(key, "—"))

        sub_bits = []
        if top_m and top_m != "—":
            sub_bits.append(f"主力 {clip(top_m, 16)}")
        if peak_t > 0 and peak_d:
            sub_bits.append(f"峰值 {fmt_tokens(peak_t)} ({peak_d[5:]})")
        if k["msgs"] > 0:
            sub_bits.append(f"{k['msgs']:,} 响应 · {k['nsessions']} 会话")
        if k["in"] or k["out"]:
            sub_bits.append(f"输入/输出 {fmt_tokens(k['in'])} / {fmt_tokens(k['out'])}")
        self.kpi_sub_lab.setText(" · ".join(sub_bits) if sub_bits else "已接入多平台实时额度与本地统计")

        act = data["activity"]
        if self._wide:
            self.heat_title.setText(f"活跃热力图 · {act['active']}天活跃 · 连{act['streak']}天 / 最长{act['best']}天")
        else:
            self.heat_title.setText(f"活跃热力图 · {act['active']}天")
        self.heat_title.setToolTip(f"{act['active']}天活跃 · 连续 {act['streak']}天 / 最长 {act['best']}天")
        self.heatmap.set_days(act["days"], mode=self._heat_mode)

        # ---- 按平台独立整合区块：每个已启用/有数据的平台各占一个清晰区块 ----
        _clear(self.tool_lay)
        sections = data.get("platform_sections") or []
        if not sections:
            empty_box, eb = _box()
            eb.addWidget(_lab("暂无已接入平台的统计或额度记录，可点上方「＋ 平台」启用。", "sub", wrap=True))
            self.tool_lay.addWidget(empty_box)
        else:
            for sec in sections:
                self.tool_lay.addWidget(PlatformSectionCard(sec, wide=self._wide, privacy=privacy, usd_cny=rate))

    def _render_trends(self, data):
        raw = data["daily_series"]
        is_cost = self._trend_metric == "cost"
        val_idx = 1 if is_cost else 0
        fmt = fmt_money if is_cost else fmt_tokens

        # 计算各系列总计，确定图例顺序与配色
        totals = {}
        for day in raw:
            src = day["by_tool"] if self._trend_group == "tool" else day["by_model"]
            for k, pair in src.items():
                totals[k] = totals.get(k, 0.0) + float(pair[val_idx])
        ranked = [k for k, v in sorted(totals.items(), key=lambda kv: -kv[1]) if v > 0]
        top_keys = ranked[:6]
        has_other = len(ranked) > 6

        color_map = {}
        label_map = {}
        from .agent_stats import AGENT_META
        for idx, k in enumerate(top_keys):
            if self._trend_group == "tool":
                if k.startswith("agent:"):
                    aid = k.split(":", 1)[1]
                    meta = AGENT_META.get(aid, (aid, "🔌", MODEL_COLORS[idx % len(MODEL_COLORS)]))
                    color_map[k] = meta[2]
                    label_map[k] = meta[0]
                else:
                    color_map[k] = provider_rgb(k)
                    label_map[k] = {"claude": "Claude", "codex": "Codex", "antigravity": "Gemini"}.get(k, k)
            else:
                color_map[k] = MODEL_COLORS[idx % len(MODEL_COLORS)]
                label_map[k] = k
        if has_other:
            color_map["__other__"] = (146, 156, 174)
            label_map["__other__"] = "其它"

        chart_series = []
        grand = 0.0
        for day in raw:
            src = day["by_tool"] if self._trend_group == "tool" else day["by_model"]
            parts = []
            other_v = 0.0
            day_tot = 0.0
            for k in top_keys:
                v = float((src.get(k) or [0, 0])[val_idx])
                if v > 0:
                    parts.append((label_map[k], v, color_map[k]))
                    day_tot += v
            if has_other:
                for k, pair in src.items():
                    if k not in top_keys:
                        other_v += float(pair[val_idx])
                if other_v > 0:
                    parts.append((label_map["__other__"], other_v, color_map["__other__"]))
                    day_tot += other_v
            grand += day_tot
            chart_series.append((day["date"], parts, day_tot))

        self.trend_sum_lab.setText(f"合计 {fmt(grand)}")
        self.trend_chart.set_data(chart_series, mode=self._trend_mode, formatter=fmt)

        # 图例汇总表
        _clear(self.legend_lay)
        self.legend_lay.addWidget(_lab("分布汇总", "h"))
        if not top_keys:
            self.legend_lay.addWidget(_lab("暂无趋势数据", "sub"))
            return
        legend_keys = list(top_keys) + (["__other__"] if has_other else [])
        for k in legend_keys:
            v = sum(float(pair[val_idx]) for d in raw for sk, pair in (d["by_tool"] if self._trend_group == "tool" else d["by_model"]).items()
                    if (sk == k if k != "__other__" else sk not in top_keys))
            sh = (v / grand * 100) if grand > 0 else 0.0
            row = QHBoxLayout()
            row.setSpacing(6)
            sw = QLabel("■")
            sw.setStyleSheet("color: rgb(%d, %d, %d);" % tuple(color_map[k]))
            row.addWidget(sw)
            row.addWidget(_lab(clip(label_map[k], 24), "sub"), 1)
            row.addWidget(_lab(f"{fmt(v)}  {sh:.1f}%", "sub"))
            self.legend_lay.addLayout(row)

    def _export_csv(self):
        from PySide6.QtWidgets import QFileDialog
        from . import reports
        default_name = f"claude-pet-usage-{self._period}-{datetime.date.today().isoformat()}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "导出 CSV 用量报告", default_name, "CSV 表格 (*.csv)")
        if not path:
            return False
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            reports.export_stats_csv(self._snapshot(), path, range_key=self._period)
            self.export_msg_lab.setText("✓ 已导出 CSV 账单")
            return True
        except Exception as exc:
            self.export_msg_lab.setText(f"导出失败：{exc}")
            return False

    def _export_json(self):
        from PySide6.QtWidgets import QFileDialog
        from . import reports
        default_name = f"claude-pet-usage-{self._period}-{datetime.date.today().isoformat()}.json"
        path, _ = QFileDialog.getSaveFileName(self, "导出 JSON 用量数据", default_name, "JSON 文件 (*.json)")
        if not path:
            return False
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            reports.export_stats_json(self._snapshot(), path, range_key=self._period)
            self.export_msg_lab.setText("✓ 已导出 JSON 数据")
            return True
        except Exception as exc:
            self.export_msg_lab.setText(f"导出失败：{exc}")
            return False

    def _export_share_card(self):
        from PySide6.QtWidgets import QApplication, QFileDialog
        from . import reports
        uni = self._snapshot()
        anim = getattr(self.pet, "anim", None)
        pet_name = "Hanaki"
        if anim and hasattr(anim, "available_skins") and hasattr(anim, "active_skin_id"):
            cur = anim.active_skin_id()
            for s in anim.available_skins():
                if s.get("id") == cur:
                    pet_name = str(s.get("label") or "Hanaki")
                    break
        img = reports.render_usage_report_image(uni, range_key=self._period, pet_name=pet_name)
        QApplication.clipboard().setImage(img)
        default_name = f"claude-pet-report-{self._period}-{datetime.date.today().isoformat()}.png"
        path, _ = QFileDialog.getSaveFileName(self, "保存分享卡片 PNG（已复制到剪贴板）", default_name, "PNG 图片 (*.png)")
        if path:
            if not path.lower().endswith(".png"):
                path += ".png"
            img.save(path, "PNG")
            self.export_msg_lab.setText("✓ 已保存 PNG 并复制到剪贴板")
        else:
            self.export_msg_lab.setText("✓ 分享卡片已复制到剪贴板，可直接粘贴")
        return True
