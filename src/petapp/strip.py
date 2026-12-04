# -*- coding: utf-8 -*-
"""屏幕顶部 / 边缘的额度条与液态玻璃浮层（参考 Token Monitor）。

支持两种外观与三种停靠位置：
- 灵动圆环（默认）：
  - 顶部居中胶囊 / 左右屏幕边缘竖条（Edge Dock），展示今日用量、各平台圆环进度、活跃会话与实时 tok/s；
  - 鼠标悬停或点击展开磨砂玻璃浮层：各平台双列额度条、重置倒计时、耗尽预测、运行中会话、今日/本月汇总卡。
- 经典细条：
  - 保留原有紧凑单行细条样式。

行为：
- 展开时点任意平台打开对应详情页，点底部今日/本月汇总打开统一统计看板；
- 可拖动并记住位置，右键切换样式、停靠位置、显示项、排序、倒计时、自动收起与显示器；
- 前台全屏程序（游戏、全屏视频）自动隐藏；
- 无数据的平台显灰并标短原因，不用旧数字冒充。
"""

import json
import time

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QColor, QFont, QFontMetrics, QLinearGradient,
                           QPainter, QPainterPath, QPen)
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from . import brand_icons, winutil
from .common import (BAD, GOOD, WARN, WEEK, fmt_hm, fmt_money, fmt_tokens,
                     get_theme, is_dark_theme, is_glass_theme, palette, provider_rgb)
from .providers import win_value_text

LEVEL_RGB = {"good": GOOD, "warn": WARN, "bad": BAD, "none": (168, 174, 190)}
SIZE_PRESETS = {
    "sm": {
        "label": "小（扁平 26px）",
        "h": 26,
        "classic_h": 22,
        "ring": 20.0,
        "stroke": 2.1,
        "val_px": 11,
        "sub_px": 9,
        "pad": 9,
        "cell_gap": 10,
        "stacked": False,
    },
    "md": {
        "label": "中（标准 34px）",
        "h": 34,
        "classic_h": 26,
        "ring": 26.0,
        "stroke": 2.4,
        "val_px": 11,
        "sub_px": 9,
        "pad": 11,
        "cell_gap": 12,
        "stacked": True,
    },
    "lg": {
        "label": "大（醒目 42px）",
        "h": 42,
        "classic_h": 30,
        "ring": 32.0,
        "stroke": 2.8,
        "val_px": 13,
        "sub_px": 10,
        "pad": 13,
        "cell_gap": 14,
        "stacked": True,
    },
}
COLLAPSED_H = SIZE_PRESETS["sm"]["h"]
CLASSIC_H = SIZE_PRESETS["sm"]["classic_h"]
AUTO_HIDE_H = 5
AUTO_HIDE_W = 132
EDGE_DOCK_W = 68
POPOVER_W = 336
POPOVER_GAP = 8
PAD = 9
GAP = 12
ROW_H = 42


def age_text(age):
    if age is None:
        return ""
    if age < 90:
        return "刚刚更新"
    if age < 3600:
        return f"{int(age // 60)} 分钟前"
    if age < 86400:
        return f"{int(age // 3600)} 小时前"
    return f"{int(age // 86400)} 天前"


def short_age(age):
    if age is None:
        return ""
    if age < 90:
        return "刚刚"
    if age < 3600:
        return f"{int(age // 60)}m前"
    if age < 86400:
        return f"{int(age // 3600)}h前"
    return f"{int(age // 86400)}d前"


def short_win_value(win):
    """圆环下/旁用的超短主值：88% 或 ¥110 / $12。"""
    if win.get("balance") is not None:
        val = float(win["balance"])
        unit = (win.get("unit") or "").upper()
        if unit == "CNY":
            return f"¥{val:.0f}" if abs(val) >= 100 else f"¥{val:.1f}"
        if unit == "USD":
            return f"${val:.0f}" if abs(val) >= 100 else f"${val:.1f}"
        return win_value_text(win)
    if win.get("used") is not None:
        return f"{max(0.0, 100.0 - float(win['used'])):.0f}%"
    return "?"


def _pick_secondary_window(wins):
    """挑出第二窗口（优先周额度 / 7d，供下半圆弧与紧凑周余量展示）。"""
    if not wins or len(wins) < 2:
        return None
    for w in wins[1:]:
        k = str(w.get("key") or "").lower()
        lb = str(w.get("label") or "").lower()
        if any(tok in k or tok in lb for tok in ("seven", "week", "7d", "周")):
            return w
    return wins[1]


def cell_model(state, now=None, countdown=True):
    """一个提供方的状态 -> 格子里要画的东西。纯函数，方便测。"""
    now = time.time() if now is None else now
    wins = state.get("windows") or []
    main = wins[0] if wins else None
    sec = _pick_secondary_window(wins)
    raw_name = (state.get("name") or state["id"]).replace(" (AG)", "").strip()
    cell = {
        "id": state["id"],
        "kind": state.get("kind") or state["id"],
        "name": state.get("name") or state["id"],
        "short_name": raw_name,
        "icon": state.get("icon") or "•",
        "panel": state.get("panel") or "providers",
        "grey": main is None,
        "reason": state.get("error") or "等数据",
        "value": "",
        "short_value": "",
        "frac": None,
        "level": "none",
        "countdown": "",
        "week_frac": None,
        "week_short_value": "",
        "week_level": "none",
        "week_label": "",
        "rows": [],
        "age": age_text(state.get("age")),
        "short_age": short_age(state.get("age")),
    }
    if main is not None:
        cell["value"] = win_value_text(main)
        cell["short_value"] = short_win_value(main)
        cell["frac"] = main.get("frac")
        cell["level"] = main.get("level") or "none"
        reset = main.get("resets_at")
        if countdown and reset and reset > now:
            cell["countdown"] = fmt_hm(reset - now)
    if sec is not None and sec.get("frac") is not None:
        cell["week_frac"] = sec.get("frac")
        cell["week_short_value"] = short_win_value(sec)
        cell["week_level"] = sec.get("level") or "none"
        cell["week_label"] = str(sec.get("label") or "周")
    for w in wins:
        line = {
            "key": w.get("key") or "",
            "label": w.get("label") or "",
            "value": win_value_text(w),
            "short_value": short_win_value(w),
            "frac": w.get("frac"),
            "level": w.get("level") or "none",
            "reset": "",
            "reset_short": "",
            "detail": w.get("detail") or "",
        }
        if w.get("resets_at") and w["resets_at"] > now:
            hm = fmt_hm(w["resets_at"] - now)
            line["reset"] = hm + " 后重置"
            line["reset_short"] = "重置 " + hm
        cell["rows"].append(line)
    return cell


class StripPrefs:
    """顶部/边缘额度条设置：开关、样式、尺寸、停靠位置、显示项、顺序、倒计时、自动收起、显示器、位置。"""

    def __init__(self, settings):
        self.s = settings
        self.enabled = _bool(settings.value("strip", True))
        self.countdown = _bool(settings.value("strip_countdown", True))
        self.auto_hide = _bool(settings.value("strip_auto_hide", False))
        self.screen = str(settings.value("strip_screen", "") or "")
        style = str(settings.value("strip_style", "ring") or "ring").lower()
        self.style = style if style in ("ring", "classic") else "ring"
        dock = str(settings.value("strip_dock", "top") or "top").lower()
        self.dock = dock if dock in ("top", "right", "left") else "top"
        sz = str(settings.value("strip_size", "sm") or "sm").lower()
        self.size = sz if sz in SIZE_PRESETS else "sm"
        self.show_today = _bool(settings.value("strip_show_today", True))
        self.show_sessions = _bool(settings.value("strip_show_sessions", True))
        try:
            raw = json.loads(settings.value("strip_layout", "") or "{}")
        except (TypeError, ValueError):
            raw = {}
        self.order = [str(x) for x in raw.get("order") or []]
        self.hidden = set(str(x) for x in raw.get("hidden") or [])
        try:
            self.offset = [int(v) for v in (raw.get("offset") or [0, 0])][:2]
        except (TypeError, ValueError):
            self.offset = [0, 0]

    def arrange(self, ids):
        """按记住的顺序排，新出现的接在后面。"""
        known = [i for i in self.order if i in ids]
        return known + [i for i in ids if i not in known]

    def visible(self, ids):
        return [i for i in self.arrange(ids) if i not in self.hidden]

    def move(self, ids, pid, step):
        order = self.arrange(ids)
        if pid not in order:
            return
        i = order.index(pid)
        j = max(0, min(len(order) - 1, i + step))
        order[i], order[j] = order[j], order[i]
        self.order = order
        self.save()

    def save(self):
        self.s.setValue("strip", self.enabled)
        self.s.setValue("strip_countdown", self.countdown)
        self.s.setValue("strip_auto_hide", self.auto_hide)
        self.s.setValue("strip_screen", self.screen)
        self.s.setValue("strip_style", self.style)
        self.s.setValue("strip_dock", self.dock)
        self.s.setValue("strip_size", self.size)
        self.s.setValue("strip_show_today", self.show_today)
        self.s.setValue("strip_show_sessions", self.show_sessions)
        self.s.setValue("strip_layout", json.dumps({"order": self.order, "hidden": sorted(self.hidden),
                                                    "offset": self.offset}))


def _bool(v):
    if isinstance(v, str):
        return v.lower() in ("1", "true", "yes")
    return bool(v)


def _accent_for_cell(cell):
    if cell["grey"]:
        return palette()["grey"]
    lv = cell.get("level") or "none"
    if lv == "bad":
        return BAD
    if lv == "warn":
        return WARN
    return provider_rgb(cell.get("kind"))


class QuotaStrip(QWidget):
    open_page = Signal(str, str)        # (面板页 claude / codex / providers, 提供方 id)
    open_dashboard = Signal()           # 点击底部今日/本月汇总 -> 打开统一统计页
    closed = Signal()                   # 右键"关掉顶部额度条"
    order_changed = Signal()            # 排序或显示项变化时通知设置页/总览同步

    def __init__(self, providers, settings, fullscreen_check=None, stats_fn=None):
        super().__init__(None)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                            | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.providers = providers          # 可调用：返回 {id: Provider}
        self.stats_fn = stats_fn            # 可选：返回今日/本月/会话/速率/预测快照
        self.prefs = StripPrefs(settings)
        self.fullscreen_check = fullscreen_check or winutil.foreground_fullscreen
        self.expanded = False
        self.cells = []
        self._meta = {}                     # stats_fn 快照
        self._rects = []                    # [(QRectF, cell)]
        self._summary_rect = None           # 点击底部汇总卡区域
        self._dock_rect = None              # 竖向边缘栏自身区域
        self._pop_rect = None               # 浮层卡片区域
        self._hover_id = None
        self._press = None
        self._press_pos = None
        self._dragged = False
        self._fs_hidden = False
        self._bound = []
        self._render_sig = None

        self._font = QFont()
        self._font.setFamilies(["Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI"])
        self._font.setPixelSize(12)
        self._bold = QFont(self._font)
        self._bold.setBold(True)
        self._small = QFont(self._font)
        self._small.setPixelSize(10)
        self._tiny = QFont(self._font)
        self._tiny.setPixelSize(9)
        self._big = QFont(self._font)
        self._big.setPixelSize(15)
        self._big.setBold(True)
        self._icon_font = QFont(self._font)
        self._icon_font.setPixelSize(14)
        self._icon_font.setBold(True)

        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.timeout.connect(lambda: self.set_expanded(False))
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start(10000)             # 10 秒核一次倒计时与用量摘要
        self._fs_timer = QTimer(self)
        self._fs_timer.timeout.connect(self._check_fullscreen)
        self._fs_timer.start(1500)
        self.bind_providers()
        self.refresh(force=True)

    # ---------------- 数据 ----------------

    def bind_providers(self):
        """监听提供方的 changed 信号，数据变了立刻刷新，不靠每秒盲刷。"""
        for p in self._bound:
            try:
                p.changed.disconnect(self._on_provider_changed)
            except (RuntimeError, TypeError):
                pass
        self._bound = []
        for p in self.providers().values():
            try:
                p.changed.connect(self._on_provider_changed)
                self._bound.append(p)
            except Exception:
                pass

    def _on_provider_changed(self):
        if self.prefs.enabled:
            self.refresh()

    def _on_tick(self):
        if self.isVisible():
            self.refresh()

    def provider_ids(self):
        return list(self.providers().keys())

    def _fetch_meta(self):
        if not callable(self.stats_fn):
            return {}
        try:
            data = self.stats_fn()
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    @staticmethod
    def _cell_sig(cell):
        return (
            cell["id"], cell["name"], cell["icon"], cell["grey"], cell["reason"],
            cell["value"], round(cell["frac"], 3) if cell["frac"] is not None else None,
            cell["level"], cell["countdown"], cell["age"],
            tuple((r["label"], r["value"], r["level"], r["reset"], r["detail"]) for r in cell["rows"]),
        )

    def _active_providers(self, now=None):
        now = time.time() if now is None else now
        provs = self.providers()
        active = {}
        for pid, p in provs.items():
            st = p.state(now)
            if st.get("error_kind") == "off":
                continue
            active[pid] = (p, st)
        return active

    def refresh(self, force=False):
        now = time.time()
        active = self._active_providers(now)
        cells = [cell_model(active[i][1], now, self.prefs.countdown)
                 for i in self.prefs.visible(list(active)) if i in active]
        meta = self._fetch_meta()
        meta_sig = (
            int(meta.get("today_tokens") or 0),
            round(float(meta.get("today_cost") or 0.0), 2),
            int(meta.get("month_tokens") or 0),
            round(float(meta.get("month_cost") or 0.0), 2),
            int(meta.get("running_count") or 0),
            int(round(float(meta.get("tok_s") or 0.0))),
            len(meta.get("sessions") or []),
            tuple(sorted((meta.get("plans") or {}).items())),
            tuple(sorted((meta.get("forecasts") or {}).items())),
        )
        sig = (
            self.expanded, self.prefs.style, self.prefs.dock, self.prefs.size, self.prefs.auto_hide,
            self.prefs.show_today, self.prefs.show_sessions, get_theme(),
            tuple(self._cell_sig(c) for c in cells), meta_sig,
        )
        had_cells = bool(self.cells)
        self.cells = cells
        self._meta = meta
        if not force and sig == self._render_sig:
            return
        self._render_sig = sig
        self._relayout()
        self.update()
        if had_cells != bool(cells):
            self.apply_visibility()

    def apply_visibility(self):
        """开着、没被全屏挡、有格子可画，才显示。"""
        want = self.prefs.enabled and not self._fs_hidden and bool(self.cells)
        if want and not self.isVisible():
            self.refresh()
            self.show()
            self.raise_()
        elif not want and self.isVisible():
            self.hide()

    def set_enabled(self, on):
        self.prefs.enabled = bool(on)
        self.prefs.save()
        self.refresh(force=True)
        self.apply_visibility()

    def set_style(self, style):
        target = style if style in ("ring", "classic") else "ring"
        if target != self.prefs.style:
            self.prefs.style = target
            self.prefs.save()
            self.refresh(force=True)
            self.order_changed.emit()

    def set_dock(self, dock):
        target = dock if dock in ("top", "right", "left") else "top"
        if target != self.prefs.dock:
            self.prefs.dock = target
            self.prefs.offset = [0, 0]
            self.prefs.save()
            self.refresh(force=True)
            self.order_changed.emit()

    def set_size(self, size):
        target = str(size or "sm").lower()
        if target not in SIZE_PRESETS:
            target = "sm"
        if target != self.prefs.size:
            self.prefs.size = target
            self.prefs.save()
            self.refresh(force=True)
            self.order_changed.emit()

    def _size_cfg(self):
        return SIZE_PRESETS.get(self.prefs.size, SIZE_PRESETS["sm"])

    def _size_fonts(self):
        cfg = self._size_cfg()
        f_val = QFont(self._bold)
        f_val.setPixelSize(cfg["val_px"])
        f_sub = QFont(self._small)
        f_sub.setPixelSize(cfg["sub_px"])
        return f_val, f_sub

    # ---------------- 尺寸和位置 ----------------

    def _is_edge_dock(self):
        return self.prefs.style == "ring" and self.prefs.dock in ("right", "left")

    def _is_slim_hidden(self):
        return self.prefs.auto_hide and not self.expanded

    def _has_today_chip(self):
        if not self.prefs.show_today:
            return False
        return bool((self._meta.get("today_tokens") or 0) > 0 or (self._meta.get("today_cost") or 0) > 0)

    def _has_session_chip(self):
        if not self.prefs.show_sessions:
            return False
        return bool((self._meta.get("running_count") or 0) > 0 or (self._meta.get("tok_s") or 0) > 0)

    def _classic_cell_width(self, cell):
        fm, fb, fs = QFontMetrics(self._font), QFontMetrics(self._bold), QFontMetrics(self._small)
        if not self.expanded:
            w = fb.horizontalAdvance(f"{cell['icon']} {cell['name']}") + 6
            if cell["grey"]:
                return w + fm.horizontalAdvance(cell["reason"])
            w += fm.horizontalAdvance(cell["value"]) + 6 + 34
            if cell["countdown"]:
                w += 6 + fs.horizontalAdvance(cell["countdown"])
            return w
        w = fb.horizontalAdvance(f"{cell['icon']} {cell['name']}")
        for r in cell["rows"]:
            w = max(w, fm.horizontalAdvance(f"{r['label']}  {r['value']}") + 8,
                    fs.horizontalAdvance(r["reset"] + ("  " + r["detail"] if r["detail"] else "")))
        w = max(w, fs.horizontalAdvance(cell["age"] or cell["reason"]), fm.horizontalAdvance(cell["reason"]))
        return min(260, w + 4)

    def _ring_top_cell_width(self, cell):
        cfg = self._size_cfg()
        f_val, f_sub = self._size_fonts()
        fb, fs = QFontMetrics(f_val), QFontMetrics(f_sub)
        ring_d = cfg["ring"]
        if cell["grey"]:
            return ring_d + 6 + fs.horizontalAdvance(cell["reason"])
        main_w = fb.horizontalAdvance(cell["short_value"] or cell["value"])
        if cell.get("week_short_value"):
            wk_txt = f"周{cell['week_short_value']}"
            if cfg["stacked"]:
                return ring_d + 6 + max(main_w, fs.horizontalAdvance(wk_txt))
            return ring_d + 5 + main_w + 4 + fs.horizontalAdvance(wk_txt)
        return ring_d + 6 + main_w

    def _popover_provider_height(self, cell):
        plans = self._meta.get("plans") or {}
        forecasts = self._meta.get("forecasts") or {}
        h = 24  # header row
        if cell["grey"]:
            h += 22
        else:
            rows = cell["rows"]
            if len(rows) >= 2:
                # 前两个窗口并排显示（Session | Weekly），其余逐行
                extra = max(0, len(rows) - 2)
                h += 42 + extra * 36
            else:
                h += 40
            if forecasts.get(cell["id"]):
                h += 18
        if plans.get(cell["id"]):
            pass  # plan 放在 header 右侧，不占额外高度
        return h + 8

    def _popover_height(self):
        h = 12
        for i, cell in enumerate(self.cells):
            if i:
                h += 8
            h += self._popover_provider_height(cell)
        sessions = (self._meta.get("sessions") or [])[:3] if self.prefs.show_sessions else []
        if sessions:
            h += 10 + 20 + len(sessions) * 38
        if self.prefs.show_today and (
            (self._meta.get("today_tokens") or 0) > 0
            or (self._meta.get("month_tokens") or 0) > 0
            or (self._meta.get("today_cost") or 0) > 0
            or (self._meta.get("month_cost") or 0) > 0
        ):
            h += 12 + 56
        return h + 12

    def _edge_dock_height(self):
        h = 14
        if self._has_today_chip():
            h += 46
        for c in self.cells:
            h += 68 if (not c["grey"] and c.get("week_short_value")) else 58
        if self._has_session_chip() or (self._meta.get("sessions") or []):
            h += 46
        if (self._meta.get("tok_s") or 0) > 0:
            h += 32
        return max(96, h + 10)

    def _classic_expanded_height(self):
        rows = max([len(c["rows"]) for c in self.cells] + [1])
        return 30 + rows * ROW_H + 22

    def _relayout(self):
        self._summary_rect = None
        self._dock_rect = None
        self._pop_rect = None
        self._rects = []
        cfg = self._size_cfg()

        if self._is_slim_hidden():
            if self._is_edge_dock():
                w, h = AUTO_HIDE_H, AUTO_HIDE_W
            else:
                w, h = AUTO_HIDE_W, AUTO_HIDE_H
            if (w, h) != (self.width(), self.height()):
                self.resize(int(w), int(h))
            self.place()
            return

        # --- 模式 1：经典细条 ---
        if self.prefs.style == "classic":
            widths = [self._classic_cell_width(c) for c in self.cells]
            w = max(80, PAD * 2 + sum(widths) + GAP * max(0, len(widths) - 1))
            h = self._classic_expanded_height() if self.expanded else cfg["classic_h"]
            if (w, h) != (self.width(), self.height()):
                self.resize(int(w), int(h))
            x = PAD
            for cell, cw in zip(self.cells, widths):
                self._rects.append((QRectF(x - GAP / 2, 0, cw + GAP, h), cell))
                x += cw + GAP
            self.place()
            return

        # --- 模式 2：灵动圆环 · 左右边缘竖条 (Edge Dock) ---
        if self._is_edge_dock():
            dock_h = self._edge_dock_height()
            if not self.expanded:
                w, h = EDGE_DOCK_W, dock_h
                self._dock_rect = QRectF(0, 0, EDGE_DOCK_W, dock_h)
                y = 14 + (46 if self._has_today_chip() else 0)
                for cell in self.cells:
                    step = 68 if (not cell["grey"] and cell.get("week_short_value")) else 58
                    self._rects.append((QRectF(0, y, EDGE_DOCK_W, step - 2), cell))
                    y += step
            else:
                pop_h = self._popover_height()
                h = max(dock_h, pop_h)
                w = POPOVER_W + POPOVER_GAP + EDGE_DOCK_W
                dock_y = (h - dock_h) / 2
                pop_y = (h - pop_h) / 2
                if self.prefs.dock == "right":
                    self._pop_rect = QRectF(0, pop_y, POPOVER_W, pop_h)
                    self._dock_rect = QRectF(POPOVER_W + POPOVER_GAP, dock_y, EDGE_DOCK_W, dock_h)
                else:
                    self._dock_rect = QRectF(0, dock_y, EDGE_DOCK_W, dock_h)
                    self._pop_rect = QRectF(EDGE_DOCK_W + POPOVER_GAP, pop_y, POPOVER_W, pop_h)
                self._layout_popover_hitboxes()
            if (w, h) != (self.width(), self.height()):
                self.resize(int(w), int(h))
            self.place()
            return

        # --- 模式 3：灵动圆环 · 顶部居中胶囊（支持小 / 中 / 大 3 档尺寸）+ 展开玻璃浮层 ---
        if not self.expanded:
            f_val, f_sub = self._size_fonts()
            fb, fs = QFontMetrics(f_val), QFontMetrics(f_sub)
            pad = cfg["pad"]
            cgap = cfg["cell_gap"]
            pill_h = cfg["h"]
            x = float(pad)
            if self._has_today_chip():
                t_tok = fmt_tokens(self._meta.get("today_tokens") or 0)
                t_cost = fmt_money(self._meta.get("today_cost") or 0.0)
                if cfg["stacked"]:
                    tw = max(fb.horizontalAdvance(t_tok), fs.horizontalAdvance(t_cost) if (self._meta.get("today_cost") or 0) > 0 else 0)
                    x += tw + 14
                else:
                    today_txt = f"{t_tok} · {t_cost}" if (self._meta.get("today_cost") or 0) > 0 else t_tok
                    x += fs.horizontalAdvance(today_txt) + 14
            widths = [self._ring_top_cell_width(c) for c in self.cells]
            for cell, cw in zip(self.cells, widths):
                self._rects.append((QRectF(x - cgap / 2.0, 0, cw + cgap, pill_h), cell))
                x += cw + cgap + 1
            if self._has_session_chip():
                run_n = int(self._meta.get("running_count") or 0)
                ts = float(self._meta.get("tok_s") or 0.0)
                chip = f"● {run_n}" if run_n else ""
                if ts > 0:
                    chip = (chip + " · " if chip else "") + f"{ts:.0f}/s"
                x += fs.horizontalAdvance(chip) + 14
            w = max(96, x + pad - cgap / 2.0)
            h = pill_h
            if (w, h) != (self.width(), self.height()):
                self.resize(int(w), int(h))
            self.place()
            return

        # 顶部展开：上方保留紧凑圆环胶囊提示 + 下方磨砂玻璃详情浮层
        pop_h = self._popover_height()
        w = POPOVER_W
        h = pop_h
        self._pop_rect = QRectF(0, 0, POPOVER_W, pop_h)
        self._layout_popover_hitboxes()
        if (w, h) != (self.width(), self.height()):
            self.resize(int(w), int(h))
        self.place()

    def _layout_popover_hitboxes(self):
        pr = self._pop_rect
        if pr is None:
            return
        y = pr.top() + 12
        for i, cell in enumerate(self.cells):
            if i:
                y += 8
            bh = self._popover_provider_height(cell)
            self._rects.append((QRectF(pr.left() + 8, y, pr.width() - 16, bh), cell))
            y += bh
        sessions = (self._meta.get("sessions") or [])[:3] if self.prefs.show_sessions else []
        if sessions:
            y += 10 + 20 + len(sessions) * 38
        if self.prefs.show_today and (
            (self._meta.get("today_tokens") or 0) > 0
            or (self._meta.get("month_tokens") or 0) > 0
            or (self._meta.get("today_cost") or 0) > 0
            or (self._meta.get("month_cost") or 0) > 0
        ):
            y += 12
            self._summary_rect = QRectF(pr.left() + 12, y, pr.width() - 24, 56)

    def target_screen(self):
        for sc in QApplication.screens():
            if sc.name() == self.prefs.screen:
                return sc
        return QApplication.primaryScreen()

    def place(self):
        sc = self.target_screen()
        if sc is None:
            return
        geo = sc.geometry()
        pt = strip_pos_for(
            (geo.x(), geo.y(), geo.width(), geo.height()),
            self.width(),
            self.prefs.offset,
            dock=self.prefs.dock if self.prefs.style == "ring" else "top",
            height=self.height(),
        )
        if pt != self.pos():
            self.move(pt)
        self._sync_win_glass()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._sync_win_glass)

    def _sync_win_glass(self):
        if not self.isVisible():
            return
        try:
            dpr = self.devicePixelRatioF() or 1.0
            mode = get_theme() if is_glass_theme() else "none"
            if mode in ("glass_dark", "glass_light") and not self._is_slim_hidden():
                # 边缘展开（左右两块拼成）或收起圆形胶囊时关闭 DWM 矩形 blur，避免 Win11 8px 方圆角从 16px 胶囊外探出
                if (self._is_edge_dock() and self.expanded) or (not self.expanded and not self._is_edge_dock()):
                    winutil.apply_glass_effect(int(self.winId()), "none")
                else:
                    rad = int(8 * dpr)
                    rect = (0, 0, int(self.width() * dpr), int(self.height() * dpr))
                    winutil.apply_glass_effect(int(self.winId()), mode, rect=rect, radius=rad)
            else:
                winutil.apply_glass_effect(int(self.winId()), "none")
        except Exception:
            pass

    # ---------------- 展开 / 收起 ----------------

    def set_expanded(self, on):
        if on == self.expanded:
            return
        self.expanded = on
        self._relayout()
        self.update()

    def enterEvent(self, event):
        self._collapse_timer.stop()
        self.set_expanded(True)

    def leaveEvent(self, event):
        self._hover_id = None
        if self._press is None:
            self._collapse_timer.start(480)
        self.update()

    # ---------------- 鼠标 ----------------

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press = event.globalPosition().toPoint()
            self._press_pos = self.pos()
            self._dragged = False

    def mouseMoveEvent(self, event):
        if self._press is not None:
            delta = event.globalPosition().toPoint() - self._press
            if not self._dragged and delta.manhattanLength() < 6:
                return
            self._dragged = True
            self.move(self._press_pos + delta)
            return
        cell = self.cell_at(event.position())
        hid = cell["id"] if cell else ("__summary__" if (self._summary_rect and self._summary_rect.contains(event.position())) else None)
        if hid != self._hover_id:
            self._hover_id = hid
            self.setCursor(Qt.PointingHandCursor if hid else Qt.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self._press is None:
            return
        self._press = None
        if self._dragged:
            self._remember_position()
            return
        if not self.expanded:
            self.set_expanded(True)
            return
        if self._summary_rect and self._summary_rect.contains(event.position()):
            self.open_dashboard.emit()
            return
        cell = self.cell_at(event.position())
        if cell is not None:
            self.open_page.emit(cell["panel"], cell["id"])

    def cell_at(self, pos):
        for rect, cell in self._rects:
            if rect.contains(pos):
                return cell
        return None

    def _remember_position(self):
        """拖完记住在哪块屏幕和相对偏移；拖到左右边缘自动吸附。"""
        center = self.frameGeometry().center()
        sc = QApplication.screenAt(center) or self.target_screen()
        if sc is None:
            return
        geo = sc.geometry()
        self.prefs.screen = sc.name()
        if self._is_edge_dock():
            self.prefs.offset = [0, self.y() + self.height() // 2 - geo.center().y()]
        else:
            self.prefs.offset = [self.x() + self.width() // 2 - geo.center().x(), self.y() - geo.top()]
        self.prefs.save()
        self.place()

    def contextMenuEvent(self, event):
        cell = self.cell_at(event.position())
        self.build_menu(cell=cell).exec(event.globalPos())

    def ordered_active_providers(self):
        """返回 [(pid, provider, visible)]，顺序与顶部栏完全一致。"""
        active = self._active_providers()
        ids = self.prefs.arrange(list(active))
        return [(pid, active[pid][0], pid not in self.prefs.hidden) for pid in ids]

    def build_menu(self, cell=None):
        menu = QMenu(self)
        active = self._active_providers()
        ids = self.prefs.arrange(list(active))
        if cell is not None and cell.get("id") in ids:
            cid = cell["id"]
            cname = active[cid][0].name
            idx = ids.index(cid)
            if len(ids) > 1:
                act_l = QAction(f"⬅ 把「{cname}」左移", menu)
                act_l.setEnabled(idx > 0)
                act_l.triggered.connect(lambda _=False, p=cid: self.move_provider(p, -1))
                menu.addAction(act_l)
                act_r = QAction(f"➡ 把「{cname}」右移", menu)
                act_r.setEnabled(idx < len(ids) - 1)
                act_r.triggered.connect(lambda _=False, p=cid: self.move_provider(p, 1))
                menu.addAction(act_r)
                if idx > 0:
                    act_first = QAction(f"⇤ 把「{cname}」置顶最左", menu)
                    act_first.triggered.connect(lambda _=False, p=cid: self.move_provider_to(p, 0))
                    menu.addAction(act_first)
            act_hide = QAction(f"隐藏「{cname}」", menu)
            act_hide.triggered.connect(lambda _=False, p=cid: self._toggle_provider(p, False))
            menu.addAction(act_hide)
            menu.addSeparator()

        style_menu = menu.addMenu("外观样式")
        for key, label in (("ring", "灵动圆环（Token Monitor）"), ("classic", "经典细条")):
            act = QAction(label, style_menu)
            act.setCheckable(True)
            act.setChecked(self.prefs.style == key)
            act.triggered.connect(lambda _=False, k=key: self.set_style(k))
            style_menu.addAction(act)

        dock_menu = menu.addMenu("停靠位置")
        for key, label in (("top", "顶部居中"), ("right", "右侧边缘"), ("left", "左侧边缘")):
            act = QAction(label, dock_menu)
            act.setCheckable(True)
            act.setChecked(self.prefs.dock == key)
            act.triggered.connect(lambda _=False, k=key: self.set_dock(k))
            dock_menu.addAction(act)

        size_menu = menu.addMenu("顶部条尺寸")
        for key in ("sm", "md", "lg"):
            act = QAction(SIZE_PRESETS[key]["label"], size_menu)
            act.setCheckable(True)
            act.setChecked(self.prefs.size == key)
            act.triggered.connect(lambda _=False, k=key: self.set_size(k))
            size_menu.addAction(act)

        show = menu.addMenu("显示项")
        for pid in ids:
            act = QAction(active[pid][0].name, show)
            act.setCheckable(True)
            act.setChecked(pid not in self.prefs.hidden)
            act.triggered.connect(lambda on, p=pid: self._toggle_provider(p, on))
            show.addAction(act)
        order = menu.addMenu("排序")
        for i, pid in enumerate(ids):
            sub = order.addMenu(active[pid][0].name)
            up = QAction("左移", sub)
            up.setEnabled(i > 0)
            up.triggered.connect(lambda _=False, p=pid: self.move_provider(p, -1))
            sub.addAction(up)
            down = QAction("右移", sub)
            down.setEnabled(i < len(ids) - 1)
            down.triggered.connect(lambda _=False, p=pid: self.move_provider(p, 1))
            sub.addAction(down)
        act = QAction("重置倒计时", menu)
        act.setCheckable(True)
        act.setChecked(self.prefs.countdown)
        act.triggered.connect(self._toggle_countdown)
        menu.addAction(act)
        act = QAction("贴边自动收起", menu)
        act.setCheckable(True)
        act.setChecked(self.prefs.auto_hide)
        act.triggered.connect(self._toggle_auto_hide)
        menu.addAction(act)
        act = QAction("显示今日用量", menu)
        act.setCheckable(True)
        act.setChecked(self.prefs.show_today)
        act.triggered.connect(self._toggle_show_today)
        menu.addAction(act)
        act = QAction("显示活跃会话", menu)
        act.setCheckable(True)
        act.setChecked(self.prefs.show_sessions)
        act.triggered.connect(self._toggle_show_sessions)
        menu.addAction(act)
        screens = QApplication.screens()
        if len(screens) > 1:
            where = menu.addMenu("切换显示器")
            cur = self.target_screen()
            for i, sc in enumerate(screens):
                geo = sc.geometry()
                act = QAction(f"显示器 {i + 1}（{geo.width()}×{geo.height()}）", where)
                act.setCheckable(True)
                act.setChecked(sc is cur)
                act.triggered.connect(lambda _=False, n=sc.name(): self._use_screen(n))
                where.addAction(act)
        act = QAction("居中置顶", menu)
        act.triggered.connect(self._reset_position)
        menu.addAction(act)
        menu.addSeparator()
        act = QAction("隐藏额度条", menu)
        act.triggered.connect(lambda: (self.set_enabled(False), self.closed.emit()))
        menu.addAction(act)
        return menu

    def _toggle_provider(self, pid, on):
        if on:
            self.prefs.hidden.discard(pid)
        else:
            self.prefs.hidden.add(pid)
        self.prefs.save()
        self.refresh(force=True)
        self.apply_visibility()
        self.order_changed.emit()

    def move_provider(self, pid, step):
        """只按当前已启用的来源排序，避免和已关闭的来源空换位导致界面不动。"""
        active_ids = list(self._active_providers())
        self.prefs.move(active_ids, pid, step)
        self.refresh(force=True)
        self.order_changed.emit()

    def move_provider_to(self, pid, target_index):
        active_ids = list(self._active_providers())
        order = self.prefs.arrange(active_ids)
        if pid not in order:
            return
        order.remove(pid)
        idx = max(0, min(len(order), int(target_index)))
        order.insert(idx, pid)
        self.prefs.order = order
        self.prefs.save()
        self.refresh(force=True)
        self.order_changed.emit()

    def _move(self, pid, step):
        self.move_provider(pid, step)

    def _toggle_countdown(self, on):
        self.prefs.countdown = bool(on)
        self.prefs.save()
        self.refresh(force=True)

    def _toggle_auto_hide(self, on):
        self.prefs.auto_hide = bool(on)
        if on:
            self.prefs.offset = [self.prefs.offset[0], 0]
        self.prefs.save()
        self.refresh(force=True)

    def _toggle_show_today(self, on):
        self.prefs.show_today = bool(on)
        self.prefs.save()
        self.refresh(force=True)

    def _toggle_show_sessions(self, on):
        self.prefs.show_sessions = bool(on)
        self.prefs.save()
        self.refresh(force=True)

    def _use_screen(self, name):
        self.prefs.screen = name
        self.prefs.offset = [0, 0]
        self.prefs.save()
        self.place()

    def _reset_position(self):
        self.prefs.offset = [0, 0]
        self.prefs.save()
        self.place()

    # ---------------- 全屏时藏起来 ----------------

    def _check_fullscreen(self):
        rect = None
        try:
            rect = self.fullscreen_check()
        except Exception:
            rect = None
        hidden = False
        if rect:
            sc = self.target_screen()
            if sc is not None:
                g = sc.geometry()
                ratio = sc.devicePixelRatio() or 1.0
                cx, cy = (rect[0] + rect[2]) / 2 / ratio, (rect[1] + rect[3]) / 2 / ratio
                hidden = g.left() <= cx <= g.right() + 1 and g.top() <= cy <= g.bottom() + 1
            else:
                hidden = True
        if hidden != self._fs_hidden:
            self._fs_hidden = hidden
        self.apply_visibility()

    # ---------------- 绘制工具 ----------------

    def _worst_level_rgb(self):
        rank = {"bad": 0, "warn": 1, "good": 2, "none": 3}
        best = "none"
        for c in self.cells:
            lv = c.get("level") or "none"
            if rank.get(lv, 3) < rank.get(best, 3):
                best = lv
        return LEVEL_RGB.get(best, LEVEL_RGB["none"])

    @staticmethod
    def _paint_surface(p, rect, radius, pal):
        """绘制面板外壳：iOS 液态玻璃主题自带通透渐变与顶部镜面高光边。"""
        glass = bool(pal.get("glass"))
        dark = bool(pal.get("dark"))
        alpha = int(pal.get("card_alpha", 238))
        r = rect.adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, radius, radius)

        if glass:
            grad = QLinearGradient(r.topLeft(), r.bottomLeft())
            if dark:
                grad.setColorAt(0.0, QColor(28, 36, 54, min(244, alpha + 8)))
                grad.setColorAt(0.45, QColor(18, 24, 38, alpha))
                grad.setColorAt(1.0, QColor(12, 17, 28, min(246, alpha + 10)))
            else:
                grad.setColorAt(0.0, QColor(255, 255, 255, min(246, alpha + 10)))
                grad.setColorAt(0.5, QColor(242, 247, 255, alpha))
                grad.setColorAt(1.0, QColor(232, 239, 252, min(244, alpha + 8)))
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawPath(path)

            # 顶部液态玻璃折射高光（随透明度等比柔和缩放，低透明度时保持清透）
            p.save()
            p.setClipPath(path)
            sheen_a = max(10, min(42, int(alpha * 0.30))) if dark else max(18, min(115, int(alpha * 0.72)))
            sheen = QLinearGradient(r.topLeft(), QPoint(int(r.left()), int(r.top() + min(42, r.height() * 0.4))))
            sheen.setColorAt(0.0, QColor(255, 255, 255, sheen_a))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillRect(r, sheen)
            p.restore()

            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(*pal["border"]), 1.1))
            p.drawPath(path)
            # 内层顶部 1px 亮高光（完整避开左右圆角）
            hi = r.adjusted(1.0, 1.0, -1.0, -1.0)
            inset_x = min(hi.width() * 0.45, radius + 1.0)
            p.setPen(QPen(QColor(*pal["border_hi"]), 0.8))
            p.drawLine(QPoint(int(hi.left() + inset_x), int(hi.top())),
                       QPoint(int(hi.right() - inset_x), int(hi.top())))
        else:
            p.setPen(QPen(QColor(*pal["border"]), 1))
            p.setBrush(QColor(*pal["bg"], 240))
            p.drawPath(path)

    @staticmethod
    def _week_ring_rgb(cell):
        """下半圆周额度颜色与上半圆保持同品牌色系，仅在预警/低额时独立切换黄/红提醒。"""
        lvl = cell.get("week_level") or "none"
        if lvl == "bad":
            return BAD
        if lvl == "warn":
            return WARN
        return provider_rgb(cell.get("kind"))

    def _draw_ring(self, p, rect, frac, rgb, icon, grey=False, stroke=2.4, icon_px=10,
                   kind="", name="", inner_frac=None, inner_rgb=None):
        pal = palette()
        inset = stroke / 2.0 + 0.4
        arc_r = rect.adjusted(inset, inset, -inset, -inset)
        p.setBrush(Qt.NoBrush)
        has_week = (not grey and inner_frac is not None)

        if has_week:
            # 上下半圆双弧：上半弧 = 5 小时额度（左→右），下半弧 = 本周额度（左→右）
            # 左右 9 点 / 3 点各留 20° 呼吸缺口，单圈直径留出更大空间给中心官方图标
            gap_deg = 10
            span_deg = 180 - gap_deg * 2  # 160°
            track_pen = QPen(QColor(*pal["bar_bg"]), stroke, Qt.SolidLine, Qt.RoundCap)
            p.setPen(track_pen)
            # 上半弧底轨：170° 顺时针扫 -160° -> 10°
            p.drawArc(arc_r, (180 - gap_deg) * 16, -span_deg * 16)
            # 下半弧底轨：190° 逆时针扫 +160° -> 350°
            p.drawArc(arc_r, (180 + gap_deg) * 16, span_deg * 16)

            if frac is not None and frac > 0.005:
                p.setPen(QPen(QColor(*rgb), stroke, Qt.SolidLine, Qt.RoundCap))
                p.drawArc(arc_r, (180 - gap_deg) * 16, int(-round(span_deg * 16 * max(0.0, min(1.0, frac)))))
            if inner_frac > 0.005:
                p.setPen(QPen(QColor(*(inner_rgb or WEEK)), stroke, Qt.SolidLine, Qt.RoundCap))
                p.drawArc(arc_r, (180 + gap_deg) * 16, int(round(span_deg * 16 * max(0.0, min(1.0, inner_frac)))))
        else:
            p.setPen(QPen(QColor(*pal["bar_bg"]), stroke, Qt.SolidLine, Qt.RoundCap))
            p.drawEllipse(arc_r)
            if not grey and frac is not None and frac > 0.005:
                p.setPen(QPen(QColor(*rgb), stroke, Qt.SolidLine, Qt.RoundCap))
                p.drawArc(arc_r, 90 * 16, int(-round(360 * 16 * max(0.0, min(1.0, frac)))))

        # 圆心绘制官方品牌图标（单圈无内环挤压，中心可视面积更大更清晰）
        icon_pad = stroke + 2.3
        icon_side = max(9.0, min(rect.width(), rect.height()) - icon_pad * 2.0)
        icon_r = QRectF(
            rect.center().x() - icon_side / 2.0,
            rect.center().y() - icon_side / 2.0,
            icon_side,
            icon_side,
        )
        brand_icons.paint_brand_icon(p, kind or icon, icon_r, grey=grey, name=name)

    def _bar(self, p, rect, frac, level, rgb_override=None):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(*palette()["bar_bg"]))
        rad = rect.height() / 2
        p.drawRoundedRect(rect, rad, rad)
        if frac is None or frac <= 0:
            return
        fill = QRectF(rect.left(), rect.top(), max(rect.height(), rect.width() * min(1.0, frac)), rect.height())
        col = rgb_override if rgb_override is not None else LEVEL_RGB.get(level, LEVEL_RGB["none"])
        p.setBrush(QColor(*col))
        p.drawRoundedRect(fill, rad, rad)

    # ---------------- Paint 分发 ----------------

    def paintEvent(self, event):
        pal = palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        if self._is_slim_hidden():
            r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(*self._worst_level_rgb(), 220))
            rad = min(r.width(), r.height()) / 2
            p.drawRoundedRect(r, rad, rad)
            p.end()
            return

        if self.prefs.style == "classic":
            self._paint_classic(p, pal)
            p.end()
            return

        if self._is_edge_dock():
            if self._dock_rect is not None:
                self._paint_edge_dock(p, self._dock_rect, pal)
            if self.expanded and self._pop_rect is not None:
                self._paint_glass_popover(p, self._pop_rect, pal)
            p.end()
            return

        if not self.expanded:
            self._paint_ring_top_pill(p, pal)
        elif self._pop_rect is not None:
            self._paint_glass_popover(p, self._pop_rect, pal)
        p.end()

    # ---------------- 顶部灵动双半圆胶囊（支持小 / 中 / 大 3 档尺寸） ----------------

    def _paint_ring_top_pill(self, p, pal):
        cfg = self._size_cfg()
        f_val, f_sub = self._size_fonts()
        fb, fs = QFontMetrics(f_val), QFontMetrics(f_sub)
        r = QRectF(self.rect())
        h = self.height()
        self._paint_surface(p, r, h / 2.0, pal)
        pad = float(cfg["pad"])
        cgap = float(cfg["cell_gap"])
        x = pad
        sep_pad = max(5, int(h * 0.22))

        if self._has_today_chip():
            t_tok = fmt_tokens(self._meta.get("today_tokens") or 0)
            t_cost = fmt_money(self._meta.get("today_cost") or 0.0)
            has_cost = (self._meta.get("today_cost") or 0) > 0
            if cfg["stacked"]:
                tw = max(fb.horizontalAdvance(t_tok), fs.horizontalAdvance(t_cost) if has_cost else 0)
                if has_cost:
                    top_y = (h - 24) / 2.0
                    p.setFont(f_val)
                    p.setPen(QColor(*pal["ink"]))
                    p.drawText(QRectF(x, top_y, tw + 4, 13), Qt.AlignLeft | Qt.AlignVCenter, t_tok)
                    p.setFont(f_sub)
                    p.setPen(QColor(*pal["muted"]))
                    p.drawText(QRectF(x, top_y + 12, tw + 4, 12), Qt.AlignLeft | Qt.AlignVCenter, t_cost)
                else:
                    p.setFont(f_val)
                    p.setPen(QColor(*pal["ink"]))
                    p.drawText(QRectF(x, 0, tw + 4, h), Qt.AlignLeft | Qt.AlignVCenter, t_tok)
                x += tw + 8
            else:
                today_txt = f"{t_tok} · {t_cost}" if has_cost else t_tok
                cw = fs.horizontalAdvance(today_txt)
                p.setFont(f_sub)
                p.setPen(QColor(*pal["muted"]))
                p.drawText(QRectF(x, 0, cw + 4, h), Qt.AlignLeft | Qt.AlignVCenter, today_txt)
                x += cw + 8
            p.setPen(QPen(QColor(*pal["sep"]), 1))
            p.drawLine(int(x), sep_pad, int(x), h - sep_pad)
            x += 6

        ring_d = float(cfg["ring"])
        stroke = float(cfg["stroke"])
        for i, (rect, cell) in enumerate(self._rects):
            if i:
                p.setPen(QPen(QColor(*pal["sep"]), 1))
                p.drawLine(int(rect.left()), sep_pad, int(rect.left()), h - sep_pad)
            cx = rect.left() + cgap / 2.0
            ring_rect = QRectF(cx, (h - ring_d) / 2.0, ring_d, ring_d)
            rgb = _accent_for_cell(cell)
            self._draw_ring(
                p, ring_rect, cell["frac"], rgb, cell["icon"],
                grey=cell["grey"], stroke=stroke, icon_px=10,
                kind=cell.get("kind") or cell["id"], name=cell.get("name") or "",
                inner_frac=cell.get("week_frac"), inner_rgb=self._week_ring_rgb(cell),
            )
            tx = cx + ring_d + (6 if cfg["stacked"] else 5)
            tw = max(10, rect.right() - tx - 2)
            if cell["grey"]:
                p.setFont(f_sub)
                p.setPen(QColor(*pal["grey"]))
                p.drawText(QRectF(tx, 0, tw, h), Qt.AlignLeft | Qt.AlignVCenter, cell["reason"])
            else:
                val_txt = cell["short_value"] or cell["value"]
                wk_short = cell.get("week_short_value")
                if cfg["stacked"] and wk_short:
                    line1_h = cfg["val_px"] + 2
                    line2_h = cfg["sub_px"] + 2
                    top_y = (h - (line1_h + line2_h)) / 2.0
                    p.setFont(f_val)
                    p.setPen(QColor(*pal["ink"]))
                    p.drawText(QRectF(tx, top_y, tw, line1_h), Qt.AlignLeft | Qt.AlignVCenter, val_txt)
                    p.setFont(f_sub)
                    wk_col = self._week_ring_rgb(cell) if cell.get("week_level") in ("warn", "bad") else pal["muted"]
                    p.setPen(QColor(*wk_col))
                    p.drawText(QRectF(tx, top_y + line1_h, tw, line2_h), Qt.AlignLeft | Qt.AlignVCenter, f"周{wk_short}")
                else:
                    mw = fb.horizontalAdvance(val_txt)
                    p.setFont(f_val)
                    p.setPen(QColor(*pal["ink"]))
                    p.drawText(QRectF(tx, 0, mw + 2, h), Qt.AlignLeft | Qt.AlignVCenter, val_txt)
                    if wk_short:
                        wk_txt = f"周{wk_short}"
                        p.setFont(f_sub)
                        wk_col = self._week_ring_rgb(cell) if cell.get("week_level") in ("warn", "bad") else pal["muted"]
                        p.setPen(QColor(*wk_col))
                        p.drawText(QRectF(tx + mw + 4, 0, max(8, tw - mw - 2), h), Qt.AlignLeft | Qt.AlignVCenter, wk_txt)

        if self._has_session_chip():
            run_n = int(self._meta.get("running_count") or 0)
            ts = float(self._meta.get("tok_s") or 0.0)
            sx = (self._rects[-1][0].right() + 3) if self._rects else x
            p.setPen(QPen(QColor(*pal["sep"]), 1))
            p.drawLine(int(sx), sep_pad, int(sx), h - sep_pad)
            sx += 6
            chip = f"● {run_n}" if run_n else ""
            if ts > 0:
                chip = (chip + " · " if chip else "") + f"{ts:.0f}/s"
            p.setFont(f_sub)
            p.setPen(QColor(*(GOOD if run_n else pal["muted"])))
            p.drawText(QRectF(sx, 0, self.width() - sx - pad + 4, h), Qt.AlignLeft | Qt.AlignVCenter, chip)

    # ---------------- 左右屏幕边缘竖条 (Token Monitor Edge Dock) ----------------

    def _paint_edge_dock(self, p, r, pal):
        self._paint_surface(p, r, 20, pal)
        x, y, w = r.left(), r.top() + 12, r.width()

        if self._has_today_chip():
            p.setFont(self._tiny)
            p.setPen(QColor(*pal["muted"]))
            p.drawText(QRectF(x, y, w, 12), Qt.AlignCenter, "TODAY")
            p.setFont(self._bold)
            p.setPen(QColor(*pal["ink"]))
            p.drawText(QRectF(x, y + 12, w, 16), Qt.AlignCenter, fmt_tokens(self._meta.get("today_tokens") or 0))
            p.setFont(self._small)
            p.setPen(QColor(*pal["muted"]))
            p.drawText(QRectF(x, y + 28, w, 14), Qt.AlignCenter, fmt_money(self._meta.get("today_cost") or 0.0))
            y += 46

        for cell in self.cells:
            ring_d = 36
            ring_r = QRectF(x + (w - ring_d) / 2, y, ring_d, ring_d)
            rgb = _accent_for_cell(cell)
            self._draw_ring(
                p, ring_r, cell["frac"], rgb, cell["icon"],
                grey=cell["grey"], stroke=3.0, icon_px=14,
                kind=cell.get("kind") or cell["id"], name=cell.get("name") or "",
                inner_frac=cell.get("week_frac"), inner_rgb=self._week_ring_rgb(cell),
            )
            p.setFont(self._bold if not cell["grey"] else self._tiny)
            p.setPen(QColor(*(pal["grey"] if cell["grey"] else pal["ink"])))
            val = cell["reason"] if cell["grey"] else (cell["short_value"] or cell["value"])
            p.drawText(QRectF(x + 2, y + ring_d + 2, w - 4, 15), Qt.AlignCenter, val)
            if not cell["grey"] and cell.get("week_short_value"):
                p.setFont(self._tiny)
                wk_col = self._week_ring_rgb(cell) if cell.get("week_level") in ("warn", "bad") else pal["muted"]
                p.setPen(QColor(*wk_col))
                p.drawText(QRectF(x + 2, y + ring_d + 16, w - 4, 12), Qt.AlignCenter, f"周 {cell['week_short_value']}")
                y += 68
            else:
                y += 58

        run_n = int(self._meta.get("running_count") or 0)
        sessions = self._meta.get("sessions") or []
        if self._has_session_chip() or sessions:
            p.setFont(self._tiny)
            p.setPen(QColor(*pal["muted"]))
            p.drawText(QRectF(x, y + 2, w, 12), Qt.AlignCenter, "SESSIONS")
            p.setFont(self._bold)
            p.setPen(QColor(*(GOOD if run_n else pal["ink"])))
            p.drawText(QRectF(x, y + 14, w, 15), Qt.AlignCenter, str(run_n or len(sessions)))
            icons = " ".join((self._meta.get("active_icons") or [])[:3])
            if icons:
                p.setFont(self._small)
                p.setPen(QColor(*pal["muted"]))
                p.drawText(QRectF(x, y + 29, w, 14), Qt.AlignCenter, icons)
            y += 46

        ts = float(self._meta.get("tok_s") or 0.0)
        if ts > 0:
            p.setFont(self._tiny)
            p.setPen(QColor(*pal["muted"]))
            p.drawText(QRectF(x, y, w, 12), Qt.AlignCenter, "tok/s")
            p.setFont(self._bold)
            p.setPen(QColor(*pal["ink"]))
            p.drawText(QRectF(x, y + 12, w, 16), Qt.AlignCenter, f"{ts:.0f}")

    # ---------------- 展开液态玻璃详情浮层 (Token Monitor Popover) ----------------

    def _paint_glass_popover(self, p, pr, pal):
        import sys
        rad = 8 if (pal.get("glass") and sys.platform.startswith("win") and not self._is_edge_dock()) else 16
        self._paint_surface(p, pr, rad, pal)
        plans = self._meta.get("plans") or {}
        forecasts = self._meta.get("forecasts") or {}
        dark = bool(pal.get("dark"))

        y = pr.top() + 12
        for idx, cell in enumerate(self.cells):
            if idx:
                p.setPen(QPen(QColor(*pal["sep"]), 1))
                p.drawLine(int(pr.left() + 14), int(y + 2), int(pr.right() - 14), int(y + 2))
                y += 8

            bh = self._popover_provider_height(cell)
            box = QRectF(pr.left() + 10, y, pr.width() - 20, bh - 4)
            if self._hover_id == cell["id"]:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 255, 255, 16) if dark else QColor(10, 122, 255, 16))
                p.drawRoundedRect(box, 10, 10)

            lx, rw = pr.left() + 16, pr.width() - 32
            rgb = pal["grey"] if cell["grey"] else provider_rgb(cell.get("kind"))
            # 标题行：矢量官方品牌图标 + 名称 · 更新时间    [Plan]
            brand_icons.paint_brand_icon(
                p, cell.get("kind") or cell["id"], QRectF(lx, y + 3, 16, 16),
                grey=cell["grey"], name=cell.get("name") or "",
            )
            p.setFont(self._bold)
            p.setPen(QColor(*(pal["grey"] if cell["grey"] else pal["ink"])))
            p.drawText(QRectF(lx + 21, y + 2, rw - 21, 18), Qt.AlignLeft | Qt.AlignVCenter, cell["short_name"])
            right_bits = []
            if plans.get(cell["id"]):
                right_bits.append(str(plans[cell["id"]]))
            if cell["short_age"]:
                right_bits.append(cell["short_age"])
            if right_bits:
                p.setFont(self._small)
                p.setPen(QColor(*pal["muted"]))
                p.drawText(QRectF(lx, y + 2, rw, 18), Qt.AlignRight | Qt.AlignVCenter, " · ".join(right_bits))
            cy = y + 24

            if cell["grey"]:
                p.setFont(self._small)
                p.setPen(QColor(*pal["grey"]))
                p.drawText(QRectF(lx, cy, rw, 16), Qt.AlignLeft | Qt.AlignVCenter, cell["reason"])
                y += bh
                continue

            rows = cell["rows"]
            if len(rows) >= 2:
                # 双列并排画前 2 个核心窗口（如 5小时 | 本周），与 Token Monitor 保持一致
                col_gap = 12
                col_w = (rw - col_gap) / 2
                for ci, row in enumerate(rows[:2]):
                    cx = lx + ci * (col_w + col_gap)
                    self._paint_pop_window(p, cx, cy, col_w, row, rgb, pal)
                cy += 42
                for row in rows[2:]:
                    self._paint_pop_window(p, lx, cy, rw, row, rgb, pal, compact=True)
                    cy += 36
            elif rows:
                self._paint_pop_window(p, lx, cy, rw, rows[0], rgb, pal)
                cy += 40

            fc = forecasts.get(cell["id"])
            if fc:
                p.setFont(self._small)
                is_warn = "用完" in fc or "耗尽" in fc
                p.setPen(QColor(*(WARN if is_warn else GOOD)))
                p.drawText(QRectF(lx, cy - 2, rw, 16), Qt.AlignLeft | Qt.AlignVCenter, fc)

            y += bh

        # ---- 活跃 / 最近会话 ----
        sessions = (self._meta.get("sessions") or [])[:3] if self.prefs.show_sessions else []
        if sessions:
            p.setPen(QPen(QColor(*pal["sep"]), 1))
            p.drawLine(int(pr.left() + 14), int(y + 2), int(pr.right() - 14), int(y + 2))
            y += 10
            lx, rw = pr.left() + 16, pr.width() - 32
            p.setFont(self._small)
            p.setPen(QColor(*pal["muted"]))
            p.drawText(QRectF(lx, y, rw, 16), Qt.AlignLeft | Qt.AlignVCenter, "会话")
            run_n = int(self._meta.get("running_count") or 0)
            if run_n:
                p.setPen(QColor(*GOOD))
                p.drawText(QRectF(lx, y, rw, 16), Qt.AlignRight | Qt.AlignVCenter, f"{run_n} 运行中")
            y += 20
            for s in sessions:
                p.setFont(self._bold if s.get("active") else self._font)
                p.setPen(QColor(*pal["ink"]))
                ico = s.get("icon") or "•"
                stitle = str(s.get("title") or "会话")
                fm = QFontMetrics(self._font)
                tok_txt = fmt_tokens(s.get("tokens") or 0) if (s.get("tokens") or 0) > 0 else ""
                tok_w = fm.horizontalAdvance(tok_txt) + 8 if tok_txt else 0
                elided = fm.elidedText(f"{ico} {stitle}", Qt.ElideRight, int(rw - tok_w))
                p.drawText(QRectF(lx, y, rw - tok_w, 16), Qt.AlignLeft | Qt.AlignVCenter, elided)
                if tok_txt:
                    p.setFont(self._bold)
                    p.drawText(QRectF(lx, y, rw, 16), Qt.AlignRight | Qt.AlignVCenter, tok_txt)

                # 第二行：元信息 + 迷你上下文条
                p.setFont(self._small)
                p.setPen(QColor(*pal["muted"]))
                ctx = s.get("ctx_pct")
                right_w = 68 if ctx is not None else 0
                meta_txt = QFontMetrics(self._small).elidedText(str(s.get("meta") or ""), Qt.ElideRight, int(rw - right_w))
                p.drawText(QRectF(lx, y + 17, rw - right_w, 15), Qt.AlignLeft | Qt.AlignVCenter, meta_txt)
                if ctx is not None:
                    frac = max(0.0, min(1.0, float(ctx) / 100.0))
                    bar_col = BAD if ctx >= 85 else (WARN if ctx >= 65 else pal["accent"])
                    self._bar(p, QRectF(lx + rw - 64, y + 22, 32, 4), frac, "none", rgb_override=bar_col)
                    p.setPen(QColor(*(bar_col if ctx >= 65 else pal["muted"])))
                    p.drawText(QRectF(lx + rw - 30, y + 17, 30, 15), Qt.AlignRight | Qt.AlignVCenter, f"{ctx:.0f}%")
                y += 38

        # ---- 底部今日 / 本月双汇总玻璃卡 ----
        if self._summary_rect is not None:
            sr = self._summary_rect
            gap = 8
            tw = (sr.width() - gap) / 2
            tiles = (
                ("今日", self._meta.get("today_tokens") or 0, self._meta.get("today_cost") or 0.0),
                ("本月", self._meta.get("month_tokens") or 0, self._meta.get("month_cost") or 0.0),
            )
            hovered = self._hover_id == "__summary__"
            for i, (label, tok, cost) in enumerate(tiles):
                tr = QRectF(sr.left() + i * (tw + gap), sr.top(), tw, sr.height())
                p.setPen(QPen(QColor(*pal["border"]), 0.9))
                if dark:
                    p.setBrush(QColor(255, 255, 255, 22 if hovered else 14))
                else:
                    p.setBrush(QColor(255, 255, 255, 210 if hovered else 160))
                p.drawRoundedRect(tr, 10, 10)
                p.setFont(self._small)
                p.setPen(QColor(*pal["muted"]))
                p.drawText(QRectF(tr.left() + 10, tr.top() + 5, tr.width() - 20, 13), Qt.AlignLeft, label)
                p.setFont(self._big)
                p.setPen(QColor(*pal["ink"]))
                p.drawText(QRectF(tr.left() + 10, tr.top() + 18, tr.width() - 20, 20), Qt.AlignLeft, fmt_tokens(tok))
                p.setFont(self._small)
                p.setPen(QColor(*pal["muted"]))
                p.drawText(QRectF(tr.left() + 10, tr.top() + 39, tr.width() - 20, 13), Qt.AlignLeft, fmt_money(cost))

    def _paint_pop_window(self, p, x, y, w, row, rgb, pal, compact=False):
        p.setFont(self._small)
        p.setPen(QColor(*pal["muted"]))
        lbl = row["label"].replace(" · 全部模型", "").replace("（CNY）", "")
        p.drawText(QRectF(x, y, w * 0.56, 15), Qt.AlignLeft | Qt.AlignVCenter, lbl)
        p.setFont(self._bold)
        p.setPen(QColor(*pal["ink"]))
        p.drawText(QRectF(x + w * 0.42, y, w * 0.58, 15), Qt.AlignRight | Qt.AlignVCenter, row["value"])
        bar_rgb = BAD if row["level"] == "bad" else (WARN if row["level"] == "warn" else rgb)
        self._bar(p, QRectF(x, y + 18, w, 5), row["frac"], row["level"], rgb_override=bar_rgb)
        sub = row["reset_short"] if self.prefs.countdown else ""
        if row["detail"]:
            sub = (sub + " · " if sub else "") + row["detail"]
        if sub:
            p.setFont(self._small)
            p.setPen(QColor(*pal["muted"]))
            elided = QFontMetrics(self._small).elidedText(sub, Qt.ElideRight, int(w))
            p.drawText(QRectF(x, y + 25, w, 14), Qt.AlignLeft | Qt.AlignVCenter, elided)

    # ---------------- 经典细条渲染（保持原有风格） ----------------

    def _paint_classic(self, p, pal):
        r = QRectF(self.rect())
        radius = 9 if self.expanded else self.height() / 2.0
        self._paint_surface(p, r, radius, pal)
        for i, (rect, cell) in enumerate(self._rects):
            if i:
                p.setPen(QPen(QColor(*pal["sep"]), 1))
                p.drawLine(int(rect.left()), 6, int(rect.left()), int(self.height() - 6))
            inner = rect.adjusted(GAP / 2, 0, -GAP / 2, 0)
            if self.expanded:
                self._paint_classic_expanded(p, inner, cell)
            else:
                self._paint_classic_collapsed(p, inner, cell)

    def _paint_classic_collapsed(self, p, r, cell):
        pal = palette()
        h = self.height()
        x = r.left()
        grey = cell["grey"]
        brand_icons.paint_brand_icon(
            p, cell.get("kind") or cell["id"], QRectF(x, (h - 13) / 2.0, 13, 13),
            grey=grey, name=cell.get("name") or "",
        )
        x += 16
        p.setFont(self._bold)
        p.setPen(QColor(*(pal["grey"] if grey else pal["accent"])))
        name = cell["short_name"]
        fb = QFontMetrics(self._bold)
        p.drawText(QRectF(x, 0, fb.horizontalAdvance(name) + 2, h), Qt.AlignVCenter | Qt.AlignLeft, name)
        x += fb.horizontalAdvance(name) + 6
        p.setFont(self._font)
        fm = QFontMetrics(self._font)
        if grey:
            p.setPen(QColor(*pal["grey"]))
            p.drawText(QRectF(x, 0, r.right() - x + 2, h), Qt.AlignVCenter | Qt.AlignLeft, cell["reason"])
            return
        p.setPen(QColor(*pal["ink"]))
        p.drawText(QRectF(x, 0, fm.horizontalAdvance(cell["value"]) + 2, h), Qt.AlignVCenter | Qt.AlignLeft,
                   cell["value"])
        x += fm.horizontalAdvance(cell["value"]) + 6
        self._bar(p, QRectF(x, h / 2 - 2.5, 34, 5), cell["frac"], cell["level"])
        x += 34
        if cell["countdown"]:
            p.setFont(self._small)
            p.setPen(QColor(*pal["muted"]))
            p.drawText(QRectF(x + 6, 0, r.right() - x, h), Qt.AlignVCenter | Qt.AlignLeft, cell["countdown"])

    def _paint_classic_expanded(self, p, r, cell):
        pal = palette()
        grey = cell["grey"]
        brand_icons.paint_brand_icon(
            p, cell.get("kind") or cell["id"], QRectF(r.left(), 7, 15, 15),
            grey=grey, name=cell.get("name") or "",
        )
        p.setFont(self._bold)
        p.setPen(QColor(*(pal["grey"] if grey else pal["accent"])))
        p.drawText(QRectF(r.left() + 19, 6, r.width() - 19, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   cell["short_name"])
        y = 30
        if grey:
            p.setFont(self._font)
            p.setPen(QColor(*pal["grey"]))
            p.drawText(QRectF(r.left(), y, r.width(), 18), Qt.AlignLeft | Qt.AlignVCenter, cell["reason"])
            if cell["age"]:
                p.setFont(self._small)
                p.drawText(QRectF(r.left(), y + 18, r.width(), 16), Qt.AlignLeft | Qt.AlignVCenter,
                           "上次：" + cell["age"])
            return
        for row in cell["rows"]:
            p.setFont(self._font)
            p.setPen(QColor(*pal["muted"]))
            p.drawText(QRectF(r.left(), y, r.width(), 16), Qt.AlignLeft | Qt.AlignVCenter, row["label"])
            p.setPen(QColor(*pal["ink"]))
            p.drawText(QRectF(r.left(), y, r.width(), 16), Qt.AlignRight | Qt.AlignVCenter, row["value"])
            self._bar(p, QRectF(r.left(), y + 19, r.width(), 4), row["frac"], row["level"])
            sub = row["reset"] if self.prefs.countdown else ""
            if row["detail"]:
                sub = (sub + "  " if sub else "") + row["detail"]
            if sub:
                p.setFont(self._small)
                p.setPen(QColor(*pal["muted"]))
                p.drawText(QRectF(r.left(), y + 25, r.width(), 14), Qt.AlignLeft | Qt.AlignVCenter, sub)
            y += ROW_H
        if cell["age"]:
            p.setFont(self._small)
            p.setPen(QColor(*pal["muted"]))
            p.drawText(QRectF(r.left(), self.height() - 18, r.width(), 14), Qt.AlignLeft | Qt.AlignVCenter,
                       cell["age"])


def strip_pos_for(screen_geo, width, offset, dock="top", height=COLLAPSED_H):
    """给定屏幕矩形 (左, 上, 宽, 高)、条宽/高、偏移与停靠位置，算窗口左上角。"""
    left, top, w, h = screen_geo
    if dock == "right":
        x = left + w - width
        y = top + (h - height) // 2 + offset[1]
        y = max(top, min(y, top + h - height))
        return QPoint(int(x), int(y))
    if dock == "left":
        x = left
        y = top + (h - height) // 2 + offset[1]
        y = max(top, min(y, top + h - height))
        return QPoint(int(x), int(y))
    x = left + w // 2 - width // 2 + offset[0]
    y = top + offset[1]
    x = max(left, min(x, left + w - width))
    y = max(top, min(y, top + h - COLLAPSED_H))
    return QPoint(int(x), int(y))
