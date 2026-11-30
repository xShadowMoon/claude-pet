# -*- coding: utf-8 -*-
"""屏幕顶部的额度条：每个额度来源一格，一眼看到还剩多少、多久重置。

- 平时是一条细条；鼠标放上去（或点一下）展开，显示 5 小时、本周、余额、数据是多久前的。
- 展开时点某一格，打开那个提供方的面板页。
- 可以拖到别处（记住位置），右键选显示哪些、顺序、要不要倒计时、放在哪块屏幕。
- 前台是全屏程序（游戏、全屏视频）时自动藏起来。
- 拿不到数据的格子是灰的，写原因（需要登录 / 登录过期 / 密钥不对……），不显示旧数字。

数据和头顶血条是同一份（都来自 providers 里的提供方）。
"""

import json
import time

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from . import winutil
from .common import BAD, GOOD, WARN, fmt_hm, palette
from .providers import win_value_text

LEVEL_RGB = {"good": GOOD, "warn": WARN, "bad": BAD, "none": (200, 186, 194)}
COLLAPSED_H = 26
AUTO_HIDE_H = 6
AUTO_HIDE_W = 140
PAD = 10
GAP = 14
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


def cell_model(state, now=None, countdown=True):
    """一个提供方的状态 -> 格子里要画的东西。纯函数，方便测。"""
    now = time.time() if now is None else now
    wins = state.get("windows") or []
    main = wins[0] if wins else None
    cell = {"id": state["id"], "name": state.get("name") or state["id"], "icon": state.get("icon") or "•",
            "panel": state.get("panel") or "providers", "grey": main is None,
            "reason": state.get("error") or "等数据", "value": "", "frac": None, "level": "none",
            "countdown": "", "rows": [], "age": age_text(state.get("age"))}
    if main is not None:
        cell["value"] = win_value_text(main)
        cell["frac"] = main.get("frac")
        cell["level"] = main.get("level") or "none"
        reset = main.get("resets_at")
        if countdown and reset and reset > now:
            cell["countdown"] = fmt_hm(reset - now)
    for w in wins:
        line = {"label": w.get("label") or "", "value": win_value_text(w), "frac": w.get("frac"),
                "level": w.get("level") or "none", "reset": "", "detail": w.get("detail") or ""}
        if w.get("resets_at") and w["resets_at"] > now:
            line["reset"] = fmt_hm(w["resets_at"] - now) + " 后重置"
        cell["rows"].append(line)
    return cell


class StripPrefs:
    """顶部额度条的设置：开关、显示项、顺序、倒计时、贴边自动收起、显示器、位置。"""

    def __init__(self, settings):
        self.s = settings
        self.enabled = _bool(settings.value("strip", True))
        self.countdown = _bool(settings.value("strip_countdown", True))
        self.auto_hide = _bool(settings.value("strip_auto_hide", False))
        self.screen = str(settings.value("strip_screen", "") or "")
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
        self.s.setValue("strip_layout", json.dumps({"order": self.order, "hidden": sorted(self.hidden),
                                                    "offset": self.offset}))


def _bool(v):
    if isinstance(v, str):
        return v.lower() in ("1", "true", "yes")
    return bool(v)


class QuotaStrip(QWidget):
    open_page = Signal(str, str)        # (面板页 claude / codex / providers, 提供方 id)
    closed = Signal()                   # 右键"关掉顶部额度条"
    order_changed = Signal()            # 排序或显示项变化时通知设置页/总览同步

    def __init__(self, providers, settings, fullscreen_check=None):
        super().__init__(None)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                            | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.providers = providers          # 可调用：返回 {id: Provider}
        self.prefs = StripPrefs(settings)
        self.fullscreen_check = fullscreen_check or winutil.foreground_fullscreen
        self.expanded = False
        self.cells = []
        self._rects = []                    # [(QRectF, cell)]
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
        self._small.setPixelSize(11)
        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.timeout.connect(lambda: self.set_expanded(False))
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start(10000)             # 倒计时只精确到分钟，10 秒核一次即可，省电不空转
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
        sig = (self.expanded, tuple(self._cell_sig(c) for c in cells))
        had_cells = bool(self.cells)
        self.cells = cells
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

    # ---------------- 尺寸和位置 ----------------

    def _cell_width(self, cell):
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

    def _expanded_height(self):
        rows = max([len(c["rows"]) for c in self.cells] + [1])
        return 30 + rows * ROW_H + 22

    def _is_slim_hidden(self):
        return self.prefs.auto_hide and not self.expanded

    def _relayout(self):
        if self._is_slim_hidden():
            w, h = AUTO_HIDE_W, AUTO_HIDE_H
            if (w, h) != (self.width(), self.height()):
                self.resize(int(w), int(h))
            self._rects = []
            self.place()
            return
        widths = [self._cell_width(c) for c in self.cells]
        w = PAD * 2 + sum(widths) + GAP * max(0, len(widths) - 1)
        h = self._expanded_height() if self.expanded else COLLAPSED_H
        w = max(w, 80)
        if (w, h) != (self.width(), self.height()):
            self.resize(int(w), int(h))
        self._rects = []
        x = PAD
        for cell, cw in zip(self.cells, widths):
            self._rects.append((QRectF(x - GAP / 2, 0, cw + GAP, h), cell))
            x += cw + GAP
        self.place()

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
        pt = strip_pos_for((geo.x(), geo.y(), geo.width(), geo.height()), self.width(), self.prefs.offset)
        if pt != self.pos():
            self.move(pt)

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
        if self._press is None:
            self._collapse_timer.start(500)

    # ---------------- 鼠标 ----------------

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press = event.globalPosition().toPoint()
            self._press_pos = self.pos()
            self._dragged = False

    def mouseMoveEvent(self, event):
        if self._press is None:
            return
        delta = event.globalPosition().toPoint() - self._press
        if not self._dragged and delta.manhattanLength() < 6:
            return
        self._dragged = True
        self.move(self._press_pos + delta)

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
        cell = self.cell_at(event.position())
        if cell is not None:
            self.open_page.emit(cell["panel"], cell["id"])

    def cell_at(self, pos):
        for rect, cell in self._rects:
            if rect.contains(pos):
                return cell
        return None

    def _remember_position(self):
        """拖完记住在哪块屏幕、离顶边正中间偏了多少。"""
        center = self.frameGeometry().center()
        sc = QApplication.screenAt(center) or self.target_screen()
        if sc is None:
            return
        geo = sc.geometry()
        self.prefs.screen = sc.name()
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
                # 全屏窗口在这条所在的屏幕上才藏（坐标按物理像素给，换算一下）
                cx, cy = (rect[0] + rect[2]) / 2 / ratio, (rect[1] + rect[3]) / 2 / ratio
                hidden = g.left() <= cx <= g.right() + 1 and g.top() <= cy <= g.bottom() + 1
            else:
                hidden = True
        if hidden != self._fs_hidden:
            self._fs_hidden = hidden
        self.apply_visibility()

    # ---------------- 画 ----------------

    def _worst_level_rgb(self):
        rank = {"bad": 0, "warn": 1, "good": 2, "none": 3}
        best = "none"
        for c in self.cells:
            lv = c.get("level") or "none"
            if rank.get(lv, 3) < rank.get(best, 3):
                best = lv
        return LEVEL_RGB.get(best, LEVEL_RGB["none"])

    def paintEvent(self, event):
        pal = palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        if self._is_slim_hidden():
            r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(*self._worst_level_rgb(), 220))
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
            p.end()
            return
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(*pal["border"]), 1))
        p.setBrush(QColor(*pal["bg"], 240))
        radius = 9 if self.expanded else COLLAPSED_H / 2
        p.drawRoundedRect(r, radius, radius)
        for i, (rect, cell) in enumerate(self._rects):
            if i:
                p.setPen(QPen(QColor(*pal["sep"]), 1))
                p.drawLine(int(rect.left()), 6, int(rect.left()), int(self.height() - 6))
            inner = rect.adjusted(GAP / 2, 0, -GAP / 2, 0)
            if self.expanded:
                self._paint_expanded(p, inner, cell)
            else:
                self._paint_collapsed(p, inner, cell)
        p.end()

    def _paint_collapsed(self, p, r, cell):
        pal = palette()
        h = self.height()
        x = r.left()
        grey = cell["grey"]
        p.setFont(self._bold)
        p.setPen(QColor(*(pal["grey"] if grey else pal["accent"])))
        name = f"{cell['icon']} {cell['name']}"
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

    def _paint_expanded(self, p, r, cell):
        pal = palette()
        grey = cell["grey"]
        p.setFont(self._bold)
        p.setPen(QColor(*(pal["grey"] if grey else pal["accent"])))
        p.drawText(QRectF(r.left(), 6, r.width(), 18), Qt.AlignLeft | Qt.AlignVCenter,
                   f"{cell['icon']} {cell['name']}")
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

    def _bar(self, p, rect, frac, level):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(*palette()["bar_bg"]))
        p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        if frac is None:
            return
        fill = QRectF(rect.left(), rect.top(), max(rect.height(), rect.width() * frac), rect.height())
        p.setBrush(QColor(*LEVEL_RGB.get(level, LEVEL_RGB["none"])))
        p.drawRoundedRect(fill, rect.height() / 2, rect.height() / 2)


def strip_pos_for(screen_geo, width, offset):
    """给定屏幕矩形 (左, 上, 宽, 高)、条宽和偏移，算条的左上角。方便测。"""
    left, top, w, h = screen_geo
    x = left + w // 2 - width // 2 + offset[0]
    y = top + offset[1]
    x = max(left, min(x, left + w - width))
    y = max(top, min(y, top + h - COLLAPSED_H))
    return QPoint(int(x), int(y))
