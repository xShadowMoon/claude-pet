# -*- coding: utf-8 -*-
"""协调桌宠渲染、物理交互、悬停血条与双助手。

和 Claude Code 有关的几块分在别的文件里：
    sessions.py   每个会话在干什么
    usage.py      额度和用量（头顶血条、用量面板的数据）
    approval.py   在桌宠上点"允许"
    panel.py      用量面板
"""

import math
import os
import random
import subprocess
import sys
import time
from collections import OrderedDict

from PySide6.QtCore import QPoint, QRectF, QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QCursor,
    QDesktopServices,
    QGuiApplication,
    QIcon,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (QApplication, QFileDialog, QInputDialog, QMenu, QPushButton,
                               QSystemTrayIcon, QWidget)

from . import updater, winutil
from .ambient import Ambient
from .animator import Animator
from .approval import ApprovalCard
from .bubble import Bubble
from .common import (APP_DIR, APP_VERSION, ASSET_DIR, DATA_DIR, DEFAULT_ASSET_DIR,
                     GLASS_OPACITY_DEFAULT, data_path, fmt_clock, fmt_money, fmt_span, fmt_tokens,
                     get_theme, set_glass_opacity, set_proxy, set_theme)
from .codex import CodexMonitor
from .hud import QuotaHud
from .server import BRIDGE, PENDING, STATUS, EventServer
from .sessions import STATE_RGB, Session, SessionTracker, clip, describe_tool, project_of, summarize_reply
from .states import (
    AMBIENT_MAP,
    DEFAULT_STATE,
    EVENT_MAP,
    LOCAL_EVENTS,
    MENU_STATES,
    STATES,
    WALK_STATES,
)
from . import agent_stats, backup, cc_status, hotkeys, usage_cli
from . import providers as quota_providers
from . import sync_hub
from .secret_store import SecretStore
from .strip import QuotaStrip
from .usage import UsageHub, cost_for_tokens
import threading

TICK_MS = 16                    # 约 60 帧
GRAVITY = 1500.0                # 像素/秒²
BOUNCE = 0.52                   # 撞地反弹保留多少速度
WALL_BOUNCE = 0.6
AIR_DRAG = 0.86                 # 每秒剩多少水平速度
SETTLE_SPEED = 60.0             # 慢到这个程度就算停下来了
WALK_SPEED = 78.0               # 平时溜达的速度（像素/秒）
FOLLOW_SPEED = 190.0
FOLLOW_GAP = 130.0              # 跟随时和鼠标保持的距离
DRAG_THRESHOLD = 5
MOVE_ART_SPEED = 22.0           # 水平速度超过这个就播走路动作
SLEEP_AFTER_S = 300             # 五分钟没人理就打盹
IDLE_RESET_S = 150              # 这么久没收到事件就回待机

SCALE_CHOICES = [0.45, 0.6, 0.75, 0.9, 1.1, 1.35]

FOCUS_CHOICES = [15, 25, 45, 60]   # 专注模式可选的时长（分钟）
FOCUS_REST_MIN = 5                 # 每段专注之后休息多久
CLAUDE_HOLD_S = 90                 # Claude Code 刚有动静的这段时间里，本地感知先让路
WORK_STATES = frozenset({"thinking", "working", "running", "reading", "web", "agent"})
WORK_STATE_MIN_HOLD_S = 2.8        # 干活类动作至少稳住 2.8 秒再切另一套 GIF，避免调工具时来回闪切
WORK_SAME_GIF_EXTEND_S = 1.8       # 同一套干活动作连续触发时适度续期，防止工具间隙闪回思考

IDLE_CLEANUP_CHOICES = [(15, "15 分钟"), (30, "30 分钟"), (60, "1 小时"), (120, "2 小时"), (0, "一直留着")]
APPROVAL_WAIT_CHOICES = [(60, "1 分钟"), (120, "2 分钟"), (300, "5 分钟")]
TRAY_RGB = {"waiting": STATE_RGB["waiting"], "error": STATE_RGB["error"],
            "working": STATE_RGB["working"], "done": STATE_RGB["done"]}
PANEL_TABS = {"额度": 0, "quota": 0, "统计": 1, "用量": 1, "stats": 1, "会话": 2, "sessions": 2,
              "电脑": 3, "system": 3, "codex": 4, "Codex": 4,
              "codex-sessions": 5, "codex-stats": 6,
              "设备": 7, "devices": 7,
              "其它": 8, "providers": 8, "gemini": 8, "Gemini": 8, "antigravity": 8,
              "设置": 9, "settings": 9, "总览": 10, "overview": 10}

STAT_LABELS = [
    ("sessions", "开过的会话"),
    ("prompts", "你发的消息"),
    ("turns", "完成的回合"),
    ("tools", "工具调用"),
    ("edits", "改文件"),
    ("waits", "等你确认"),
    ("approvals", "在桌宠上审批"),
    ("errors", "报错"),
]
STAT_KEYS = [k for k, _ in STAT_LABELS] + ["work_s"]

API_ERRORS = {
    "overloaded": "服务器太忙了",
    "authentication_failed": "登录失效了",
    "oauth_org_not_allowed": "这个账号没权限",
    "billing_error": "账单出问题了",
    "server_error": "服务器出错了",
    "max_output_tokens": "回答太长被截断了",
    "invalid_request": "请求有问题",
    "model_not_found": "找不到这个模型",
}


def clamp(value, low, high):
    return max(low, min(high, value))


def apply_turn_extras(s, info):
    """一轮结束后从记录里补上：上下文占用（状态栏没给的时候）、缓存还热多久、每秒输出多少 token。"""
    ctx = info.get("ctx") or {}
    if ctx.get("win") and not s.context_from_bar:
        s.context_pct = min(100.0, 100.0 * float(ctx.get("tok") or 0) / float(ctx["win"]))
    if ctx.get("ts") and ctx.get("ttl"):
        s.cache_until = float(ctx["ts"]) + float(ctx["ttl"])
    out, secs = int(info.get("out") or 0), float(info.get("seconds") or 0)
    s.tok_rate = out / secs if out > 0 and secs >= 2 else None


class Pet(QWidget):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("ClaudePet", "ClaudePet")

        self.setWindowTitle("Claude + Codex 桌宠")
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)

        # ---- 设置 ----
        st = self.settings
        self.scale = float(st.value("scale", 0.7))
        self.on_top = st.value("on_top", True, type=bool)
        self.wander_on = st.value("wander", True, type=bool)
        self.physics_on = st.value("physics", True, type=bool)
        self.follow_on = st.value("follow", False, type=bool)
        self.bubble_on = st.value("bubble", True, type=bool)
        self.use_walk_art = st.value("walk_art", True, type=bool)
        self.ambient_on = st.value("ambient", True, type=bool)
        self.sit_reminder_on = st.value("sit_reminder", True, type=bool)
        self.focus_minutes = int(st.value("focus_minutes", 25))
        self.hud_on = st.value("hud", True, type=bool)
        self.quota_alerts_on = st.value("quota_alerts", True, type=bool)
        self.fetch_quota_on = st.value("fetch_quota", True, type=bool)
        self.cli_fallback_on = st.value("cli_fallback", True, type=bool)
        self.sync_hub_on = st.value("sync_hub", False, type=bool)
        self.approvals_on = st.value("approvals", True, type=bool)
        self.approval_wait = int(st.value("approval_wait", 120))
        self.dnd = st.value("dnd", False, type=bool)
        self.privacy = st.value("privacy", False, type=bool)
        self.sound_on = st.value("sound", False, type=bool)
        self.idle_cleanup_min = int(st.value("idle_cleanup", 30))
        if st.contains("codex"):
            self.codex_on = st.value("codex", True, type=bool)
        else:
            self.codex_on = os.path.isdir(os.path.join(os.path.expanduser("~"), ".codex"))
        self.pixel_sharp = st.value("pixel_sharp", True, type=bool)
        self.skin = str(st.value("skin", "default") or "default")
        self.theme = set_theme(st.value("theme", "light"))
        self.glass_opacity = set_glass_opacity(st.value("glass_opacity", GLASS_OPACITY_DEFAULT))
        self.dialogue_pack = str(st.value("dialogue_pack", "default") or "default")
        self.quiet_hours_on = st.value("quiet_hours_on", False, type=bool)
        self.quiet_start_hour = int(st.value("quiet_start_hour", 23) or 23) % 24
        self.quiet_end_hour = int(st.value("quiet_end_hour", 8) or 8) % 24
        self.sound_done_path = str(st.value("sound_done_path", "") or "")
        self.sound_waiting_path = str(st.value("sound_waiting_path", "") or "")
        self.boss_key = str(st.value("hotkey_boss", "Alt+Shift+P") or "")
        self.dnd_key = str(st.value("hotkey_dnd", "Alt+Shift+D") or "")
        self.pet_hide_key = str(st.value("hotkey_pet_hide", "") or "")
        self.theme_key = str(st.value("hotkey_theme", "") or "")
        self._boss_hidden = False
        self._pet_only_hidden = False
        set_proxy(st.value("proxy_url", ""))
        self._paint_sig = None
        self._update_status_text = ""
        self._available_update = None
        self._updater = updater.UpdateWorker(self)
        self._updater.checked.connect(self._on_update_checked)
        self._updater.progress.connect(self._on_update_progress)
        self._updater.ready_portable.connect(self._on_update_ready_portable)
        self._updater.ready_source.connect(self._on_update_ready_source)
        self._updater.failed.connect(self._on_update_failed)

        # ---- 动画 ----
        self.anim = Animator(ASSET_DIR, DEFAULT_ASSET_DIR, pixel_sharp=self.pixel_sharp, skin=self.skin)
        self.anim.set_scale(self.scale)
        self.anim.preload_all(sorted({s["gif"] for s in STATES.values()}))

        self.base_state = DEFAULT_STATE
        self.state = DEFAULT_STATE
        self._overlay_until = 0.0
        self._gif_changed_at = 0.0
        self._work_hold_until = 0.0
        self._last_event_at = time.time()
        self._last_touch_at = time.time()
        self._claude_at = 0.0        # 最后一次真的收到 Claude Code 事件

        # 本地感知 + 专注模式，这两条不依赖任何 AI
        self.ambient = Ambient()
        self.focus_on = False
        self.focus_phase = "work"
        self.focus_end = 0.0

        # ---- 物理 ----
        self.ax = 0.0           # 脚下那个点，屏幕坐标
        self.ay = 0.0
        self.vx = 0.0
        self.vy = 0.0
        self.flying = False     # True = 被甩出去了，走重力
        self.facing = 1         # 1 朝右，-1 朝左
        self.lean = 0.0
        self.squash = 1.0
        self.bob_phase = random.random() * 6.28
        self.walk_target = None
        self.rest_until = time.time() + random.uniform(2.0, 5.0)
        self.jump_cooldown = 0.0
        self.hop_y = 0.0        # 蹦跶用的额外垂直偏移
        self.hop_v = 0.0
        self._speed_x = 0.0     # 平滑过的水平速度
        self._flip = True       # 当前素材要不要左右镜像

        # 每帧只取一次画面，省点开销
        self._pix = QPixmap()
        self._pw = 1
        self._ph = 1
        self.tray = None

        # ---- 鼠标 ----
        self._press_screen = None
        self._press_anchor = None
        self._dragging = False
        self._drag_samples = []

        # ---- 统计 ----
        self._stats_day = self._today()
        self.stats = self._load_stats()

        self.bubble = Bubble()

        # ---- 额度、会话、审批 ----
        self.hud = QuotaHud()
        self.hud.clicked.connect(self.open_panel)
        self.panel = None
        self.usage = UsageHub(fetch_quota=self.fetch_quota_on, cli_fallback=self.cli_fallback_on)
        self.usage.quota_changed.connect(self.on_quota)
        self.usage.local_changed.connect(self.on_local_usage)
        self.usage.turn_cost.connect(self.on_turn_cost)
        self.tracker = SessionTracker()
        self.codex = CodexMonitor()
        self.codex.enabled = self.codex_on
        self.codex.updated.connect(self.on_codex)
        self.codex.quota_changed.connect(self.on_codex_quota)
        self.codex.status_changed.connect(self.on_codex_quota)
        self._codex_marks = {}
        self.card = ApprovalCard()
        self.card.decided.connect(self.on_card_decided)
        self.card.focus_requested.connect(self.focus_session)
        self.pending = OrderedDict()     # 等你点的审批请求，先来先显示
        self.widgets = OrderedDict()     # 自定义小组件
        self._quota_marks = {}           # 每个额度窗口已经提醒到第几档了
        self._last_quota = {}            # 窗口 -> (已用, 重置时间)，用来认出"刷新了"
        self._done_at = 0.0
        self._started_at = time.time()
        self._greeted_quota = False
        self._hud_raise_at = 0.0
        self._hud_hover_until = 0.0
        self._last_sweep = 0.0
        self._last_rescue = time.time()
        self._card_anchor = None
        self._tray_key = "unset"
        self._tray_tip = ""
        self._tray_base = None

        self._apply_state(DEFAULT_STATE, force=True)
        self._restore_position()
        self.apply_on_top()

        self.daily_budget_usd = float(self.settings.value("daily_budget_usd", 0.0) or 0.0)
        self._budget_alert_day = ""
        self.gemini_local = {"ready": False, "at": 0.0, "found": False, "days": {}, "sessions": []}
        self.local_agents = {}
        self._gemini_scanning = False
        self._gemini_scan_at = 0.0
        self.webhook_usage = agent_stats.load_webhook_usage()
        self._webhook_usage_at = time.time()

        # ---- 事件服务 ----
        self._sync_status()
        self.server = EventServer(int(self.settings.value("port", 47828)))
        self.port = self.server.start()
        BRIDGE.received.connect(self.on_claude_event)
        BRIDGE.hook.connect(self.on_hook)
        BRIDGE.permission.connect(self.on_permission)
        BRIDGE.permission_gone.connect(self.on_permission_gone)
        BRIDGE.statusline.connect(self.on_statusline)
        BRIDGE.widget.connect(self.on_widget)
        BRIDGE.agent_event.connect(self.on_agent_event)
        BRIDGE.debug.connect(self._debug)

        # ---- 循环 ----
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(TICK_MS)
        self._last_tick = time.time()

        self._build_tray()
        self.usage.start()
        self.codex.start()

        # ---- 额度来源插件 + 屏幕顶部额度条（和头顶血条用同一份数据） ----
        self.secrets = SecretStore()
        self.providers = {}
        self.rebuild_providers()
        self.strip = QuotaStrip(lambda: self.providers, self.settings, stats_fn=self._strip_stats_snapshot)
        self.strip.open_page.connect(self.open_provider_page)
        self.strip.open_dashboard.connect(lambda: self.open_panel(force_show=True, tab="dashboard"))
        self.strip.order_changed.connect(self._on_strip_order_changed)
        QTimer.singleShot(500, self.strip.apply_visibility)
        self.sync = None
        self.sync_store = sync_hub.SyncStore(cost_fn=self._sync_cost)
        if self.sync_hub_on:
            self.start_sync_hub(quiet=True)
        from . import agent as sync_agent_mod
        self.sync_agent = sync_agent_mod.AgentWorker(on_status=self._on_sync_agent_status_bg)
        _acfg = sync_agent_mod.load_config()
        if _acfg.get("enabled") and _acfg.get("hub") and _acfg.get("secret"):
            self.sync_agent.start(_acfg)
        self.hotkeys = hotkeys.GlobalHotkeyManager(QApplication.instance())
        self._apply_hotkeys()
        QTimer.singleShot(350, self.on_codex_quota)
        QTimer.singleShot(300, self.on_quota)        # 先用上次存下的额度把血条画出来
        QTimer.singleShot(1800, self.refresh_gemini_local)

        QTimer.singleShot(600, lambda: self.trigger("session_start", {}, from_hook=False))
        QTimer.singleShot(1400, self._maybe_show_welcome)
        QTimer.singleShot(15000, self._maybe_auto_check_update)

    # ==================================================================
    # 状态
    # ==================================================================

    def _apply_state(self, name, force=False):
        if name not in STATES:
            return
        now = time.time()
        cur_gif = STATES.get(self.state, {}).get("gif")
        new_gif = STATES[name]["gif"]
        if name == self.state and not force:
            if name in WORK_STATES and name != "thinking":
                self._work_hold_until = max(getattr(self, "_work_hold_until", 0.0), now + WORK_SAME_GIF_EXTEND_S)
            return
        # 干活类动作之间（如 看代码 <-> 改文件 <-> 跑命令 <-> 思考）若切换的是不同 GIF，
        # 至少稳住 WORK_STATE_MIN_HOLD_S 秒，防止 Claude 连续/并行调工具时人物频繁闪切；
        # 等确认、完成、报错、待机与手动切换不受此限制，始终立刻生效。
        if not force and self.state in WORK_STATES and name in WORK_STATES:
            if new_gif != cur_gif and now < getattr(self, "_work_hold_until", 0.0):
                return
            if new_gif == cur_gif and name != "thinking":
                self._work_hold_until = max(getattr(self, "_work_hold_until", 0.0), now + WORK_SAME_GIF_EXTEND_S)
        self.state = name
        self.anim.play(new_gif)
        if new_gif != cur_gif or force:
            self._gif_changed_at = now
            if name in WORK_STATES and not force:
                self._work_hold_until = now + WORK_STATE_MIN_HOLD_S
            else:
                self._work_hold_until = 0.0
        self._refresh_frame()
        self._resize_to_frame()
        STATUS["state"] = name
        STATUS["base"] = self.base_state
        if self.tray is not None:
            self._update_tray(force_tip=True)

    def _resolve_dialogue(self, event_name="", state_name="", default_bubble=None):
        from . import dialogue
        return dialogue.resolve_bubble(
            getattr(self, "dialogue_pack", "default"),
            event_name=event_name,
            state_name=state_name,
            default_bubble=default_bubble,
        )

    def set_base_state(self, name, bubble=None, bubble_ms=5200):
        if name not in STATES:
            return
        self.base_state = name
        if name != "idle":
            self.walk_target = None
        if time.time() >= self._overlay_until:
            self._apply_state(name)
        text = bubble if bubble is not None else self._resolve_dialogue(state_name=name, default_bubble=STATES[name].get("bubble"))
        if text:
            self.say(text, bubble_ms)

    def play_once(self, name, bubble=None, hold_ms=None, sub=None):
        if name not in STATES:
            return
        hold = hold_ms or STATES[name].get("hold_ms") or 2500
        self._overlay_until = time.time() + hold / 1000.0
        self.walk_target = None
        self._apply_state(name)
        text = bubble if bubble is not None else self._resolve_dialogue(state_name=name, default_bubble=STATES[name].get("bubble"))
        if text:
            self.say(text, max(hold, 5200), sub=sub)

    def preview_state(self, name):
        """设置页一键试看指定动作：不打断真实会话常驻，播完自动恢复。"""
        if name not in STATES:
            return
        label = STATES[name].get("label", name)
        if name == "idle":
            self._overlay_until = 0.0
            self.set_base_state("idle", "待机中~", bubble_ms=2600)
        else:
            self.play_once(name, f"动作预览：{label}", hold_ms=3200)

    def say(self, text, duration_ms=5200, sub=None):
        if (not self.bubble_on or not text or self.card.isVisible()
                or getattr(self, "_boss_hidden", False) or getattr(self, "_pet_only_hidden", False)):
            self.bubble.dismiss()
            return
        self.bubble.say(text, duration_ms, sub=sub)
        self._place_bubble()

    def _derived_base(self):
        """按会话和专注模式，现在该摆什么常驻表情。都没有就返回 None。"""
        shown = self.tracker.display()
        if shown:
            return shown
        if self.focus_on:
            return "working" if self.focus_phase == "work" else "resting"
        return None

    def _sync_derived_state(self, reset_to_idle=False):
        """立刻把会话推导出的常驻动作同步到桌宠（不刷气泡，不等 1 秒巡检）。"""
        derived = self._derived_base()
        target = derived if derived is not None else ("idle" if reset_to_idle else None)
        if target is None:
            return
        self.base_state = target
        if target != "idle":
            self.walk_target = None
        if not self._dragging and (not self._overlay_until or time.time() >= self._overlay_until):
            self._overlay_until = 0.0
            self._apply_state(target)

    # ==================================================================
    # 事件：命令行、本地感知、老版本 hook
    # ==================================================================

    def on_claude_event(self, name, data):
        data = data or {}
        if data.get("hook_event_name") and data.get("session_id"):
            self.on_hook(data)       # 老版本的 hook 也带着完整数据，一样按会话来
            return
        self.trigger(name, data)

    def trigger(self, name, data, from_hook=True):
        data = data or {}
        if name == "say":
            text = (data.get("text") or "").strip()
            if text:
                self.say(clip(text, 120), 5000)
            return
        if name == "panel":
            tab = PANEL_TABS.get((data.get("text") or "").strip())
            self.open_panel(force_show=True, tab=tab)
            return
        rule = EVENT_MAP.get(name)
        if rule is None:
            return

        self._last_event_at = time.time()
        if name not in LOCAL_EVENTS:
            self._claude_at = self._last_event_at

        # 命令行敲 focus / rest 的时候，顺手把计时器也开起来
        if name == "focus" and not self.focus_on:
            self.start_focus(self.focus_minutes)
            return
        if name == "rest" and self.focus_on:
            self.stop_focus()

        key = rule.get("count_as")
        if key and (from_hook or name != "session_start"):
            self.stats[key] = self.stats.get(key, 0) + 1
            self._save_stats()

        bubble = rule.get("bubble")

        # 命令行可以直接指定要说的话：pet.bat done "编译过了"
        custom = (data.get("text") or "").strip()
        if custom:
            bubble = clip(custom, 60)
        elif name == "session_start" and not from_hook:
            bubble = "桌宠上线啦"
        else:
            fallback = bubble if bubble is not None else STATES.get(rule["state"], {}).get("bubble")
            bubble = self._resolve_dialogue(event_name=name, state_name=rule["state"], default_bubble=fallback)

        if rule.get("kind") == "once":
            reset = rule.get("reset_base")
            if reset:
                self.base_state = self._derived_base() or reset
            self.play_once(rule["state"], bubble, hold_ms=rule.get("hold_ms"))
        else:
            self._overlay_until = 0.0
            self.set_base_state(rule["state"], bubble)

        # 等确认的时候原地蹦两下
        if rule["state"] == "waiting":
            self.jump_cooldown = 0.0

    # ==================================================================
    # 事件：Claude Code（按会话）
    # ==================================================================

    def on_hook(self, p):
        if usage_cli.is_probe_cwd(p.get("cwd")):
            return                      # 桌宠自己读额度用的探测会话，不算真会话
        now = time.time()
        upd = self.tracker.apply(p, now)
        self._clear_stale_cards(p)
        self._enrich(p.get("session_id"))
        # 后台 hook 可能比审批请求晚到一步；只要这个会话还有卡片没点，就一直算"等你"
        s0 = self.tracker.sessions.get(p.get("session_id"))
        if s0 is not None and any(r["sid"] == s0.id for r in self.pending.values()):
            s0.state = "waiting"
            s0.kind = "waiting"
            if upd and not upd.get("quiet") and EVENT_MAP.get(upd["event"], {}).get("state") != "waiting":
                upd = dict(upd, quiet=True)
        if not upd:
            self._refresh_views()
            return
        self._claude_at = now
        self._last_event_at = now
        event = upd["event"]
        s = upd.get("session")
        sid = p.get("session_id") or ""
        path = p.get("transcript_path") or ""

        # 记账：一轮开始的时候记个底，结束的时候算这一轮花了多少
        if event == "prompt" and path:
            self.usage.mark_turn(sid, path)
        elif event == "done":
            if path:
                self.usage.finish_turn(sid, path, upd.get("seconds"))
            self._done_at = now
            self.stats["work_s"] = int(self.stats.get("work_s", 0) + (upd.get("seconds") or 0))
            self._save_stats()
            self.usage.refresh_quota()
        elif event == "api_error" and upd.get("error") == "rate_limit":
            self.usage.refresh_quota(force=True)
        elif event == "session_end":
            self._drop_cards(sid)

        if not upd.get("quiet"):
            self._react(event, upd, s)
        else:
            self._sync_derived_state(reset_to_idle=(event == "session_end"))
        self._refresh_views()

    def on_codex(self, data):
        """Codex snapshots use a separate id namespace; never enter Claude accounting."""
        if not self.codex_on:
            return
        sid = data['id']
        if data.get('removed'):
            self.tracker.sessions.pop(sid, None)
            self._sync_derived_state(reset_to_idle=True)
            self._refresh_views()
            return
        now = time.time()
        if data.get('bootstrap') and data['state'] == 'idle' and self.idle_cleanup_min and \
                now - data['last_event_at'] > self.idle_cleanup_min * 60:
            return
        s = self.tracker.sessions.get(sid)
        if s is None:
            s = self.tracker.sessions[sid] = Session(sid)
        s.provider = 'codex'
        for key in ('cwd', 'title', 'source', 'state', 'kind', 'activity', 'last_event_at',
                    'turn_started_at', 'turns', 'last_message', 'unseen', 'model',
                    'context_pct', 'tokens', 'turn_tokens', 'todo_done', 'todo_total', 'transcript'):
            if key in data:
                setattr(s, key, data[key])
        s.project = project_of(s.cwd)
        s.changed = set(data.get('changed') or [])
        s.waiting_for = s.activity if s.state == 'waiting' else ''
        ev = data.get('event')
        if ev == 'interrupt':
            self._sync_derived_state(reset_to_idle=True)
        elif ev:
            self._claude_at = self._last_event_at = now
            if ev == 'activity':
                ev = {'running': 'tool_bash', 'reading': 'tool_read', 'web': 'tool_web',
                      'agent': 'tool_agent'}.get(s.kind, 'tool_other')
            upd = {'event': ev, 'session': s, 'bubble': s.activity, 'generic': 'Codex 在干活',
                   'message': s.last_message, 'error': s.activity}
            self._react(ev, upd, s)
            if ev == 'done' and self.bubble.isVisible() and s.turn_tokens:
                if not any(w is not s for w in self.tracker.waiting()):
                    self.bubble.set_sub(f"Codex 本轮 {fmt_tokens(s.turn_tokens)} tokens（本机记录）")
        else:
            self._sync_derived_state()
        self._refresh_views()

    def on_codex_quota(self):
        five, week = self.codex.window('five_hour'), self.codex.window('seven_day')
        self.hud.set_codex(five=five['used'] if five else None,
                           five_reset=five.get('resets_at') if five else None,
                           week=week['used'] if week else None,
                           stale=any(w and (w.get('stale') or w.get('expired')) for w in (five, week)),
                           tip=self.codex.tooltip(), enabled=self.codex_on)
        STATUS['codex_usage'] = {'brief': self.codex.brief(), 'quota': self.codex.quota,
                                 'enabled': self.codex_on, 'error': self.codex.error,
                                 'quota_error': self.codex.quota_error,
                                 'refreshing': self.codex.quota_refreshing,
                                 'status': self.codex.quota_status()}
        if self.quota_alerts_on and not self.dnd and self.codex.quota_age() < 1200:
            for w in (five, week):
                if not w or w.get('expired') or w.get('stale'):
                    continue
                level = next((n for n in (100, 95, 80) if w['used'] >= n), 0)
                key = (w['key'], w.get('resets_at'))
                previous = self._codex_marks.get(key)
                self._codex_marks[key] = level
                if previous is not None and level > previous and level:
                    self.say(f"Codex {w['label']}只剩 {max(0, 100-w['used']):.0f}% 了", 5500)
        self._update_tray(force_tip=True)

    def _enrich(self, sid):
        """给会话补上好认的名字（对话标题）和它所在的窗口。"""
        s = self.tracker.sessions.get(sid) if sid else None
        if s is None:
            return
        if not s.title:
            title = self.usage.scanner.titles.get(sid)
            if title:
                s.title = clip(title, 40)
        if s.pids and not s.window_title and time.time() - getattr(s, "window_checked", 0.0) > 30:
            s.window_checked = time.time()
            _, s.window_title = winutil.session_window(s.pids)

    def _react(self, event, upd, s):
        rule = EVENT_MAP.get(event)
        if rule is None:
            return
        if event == "session_end" and time.time() - self._done_at < 8:
            return          # 刚报完这一轮的结果（比如 claude -p 跑完就退），别用"下次见"盖掉
        key = rule.get("count_as")
        if key:
            self.stats[key] = self.stats.get(key, 0) + 1
            self._save_stats()

        text = self._event_text(event, rule, upd)
        if text and s is not None:
            is_codex = (s.provider == "codex")
            if len(self.tracker.sessions) > 1:
                tag = f"Codex·{clip(s.name(), 8)}" if is_codex else clip(s.name(), 10)
                text = f"[{tag}] {text}"
            elif is_codex:
                text = f"[Codex] {text}"
        if self.dnd or self.card.isVisible():
            text = ""

        others_waiting = any(w is not s for w in self.tracker.waiting())
        if others_waiting and rule['state'] != 'waiting':
            return  # Neither provider may override another session's request for attention.
        if rule["kind"] == "once":
            reset = rule.get("reset_base")
            if reset:
                self.base_state = self._derived_base() or reset
            self.play_once(rule["state"], text, hold_ms=rule.get("hold_ms"))
        elif others_waiting and rule["state"] != "waiting":
            pass            # 别的会话在等你，先别把"等你"的样子盖掉
        else:
            self._overlay_until = 0.0
            self.set_base_state(self._derived_base() or rule["state"], text)

        if rule["state"] == "waiting":
            self.jump_cooldown = 0.0
            self._beep("waiting")
        elif event == "done":
            self._beep("done")

    def _event_text(self, event, rule, upd):
        if event == "done":
            msg = "" if self.privacy else (upd.get("message") or "")
            summary = summarize_reply(msg, 46) if msg else ""
            return f"✓ {summary}" if summary else "✓ 搞定啦"
        if event == "api_error":
            return self._api_error_text(upd.get("error"))
        if event == "session_start":
            return "开工咯"
        text = upd.get("bubble")
        if text and self.privacy:
            text = upd.get("generic") or rule.get("bubble")
        return text or rule.get("bubble")

    def _api_error_text(self, err):
        if err == "rate_limit":
            five = self.usage.window("five_hour")
            if five and five.get("resets_at"):
                return f"额度用完了…{fmt_span(five['resets_at'] - time.time())}后恢复"
            return "额度用完了，等它重置吧"
        return API_ERRORS.get(err, "API 出错了") + "，这一轮停下了"

    def on_statusline(self, data):
        """命令行版 Claude Code 的状态栏数据：上下文用了多少、官方额度百分比。"""
        sid = data.get("session_id")
        s = self.tracker.sessions.get(sid) if sid else None
        if s is not None:
            ctx = (data.get("context_window") or {}).get("used_percentage")
            if ctx is not None:
                s.context_pct = float(ctx)
                s.context_from_bar = True
            cost = (data.get("cost") or {}).get("total_cost_usd")
            if cost is not None:
                s.cost = float(cost)
            if data.get("session_name"):
                s.title = clip(data["session_name"], 40)
        rl = data.get("rate_limits")
        if isinstance(rl, dict) and rl:
            self.usage.update_from_statusline(rl)

    def on_widget(self, w):
        wid = str(w.get("id") or w.get("title") or "widget")[:40]
        if w.get("remove"):
            self.widgets.pop(wid, None)
            return
        title = str(w.get("title") or wid)[:30]
        value = str(w.get("value") if w.get("value") is not None else "")[:80]
        try:
            ttl = float(w.get("ttl") or 0)
        except (TypeError, ValueError):
            ttl = 0.0
        self.widgets[wid] = {"id": wid, "title": title, "value": value, "at": time.time(), "ttl": ttl}
        if not self.dnd:
            if w.get("alert"):
                self.play_once("alarmed", f"{title}：{value}")
            elif w.get("say"):
                self.say(f"{title}：{value}", 4000)

    # ==================================================================
    # 在桌宠上审批
    # ==================================================================

    def on_permission(self, rid, p):
        now = time.time()
        upd = self.tracker.apply(dict(p, hook_event_name="PermissionRequest"), now)
        s = upd.get("session") if upd else None
        self._enrich(p.get("session_id"))
        self._claude_at = self._last_event_at = now
        if self.dnd or not self.approvals_on:
            PENDING.resolve(rid, None)
            self._sync_derived_state()
            self._refresh_views()
            return
        self.pending[rid] = {"rid": rid, "payload": p, "sid": p.get("session_id") or "",
                             "deadline": now + self.approval_wait, "session": s}
        self.stats["waits"] = self.stats.get("waits", 0) + 1
        self._save_stats()
        self._show_next_card()
        self._overlay_until = 0.0
        self.base_state = "waiting"
        self._apply_state("waiting")
        self.jump_cooldown = 0.0
        self._beep("waiting")
        self._refresh_views()

    def _show_next_card(self):
        if self.card.isVisible() and self.card.rid in self.pending:
            self.card.set_queue(len(self.pending) - 1)
            return
        if not self.pending:
            self.card.clear()
            return
        req = next(iter(self.pending.values()))
        s = req.get("session")
        self.bubble.dismiss()
        self.card.present(req, len(self.pending) - 1, privacy=self.privacy, name=s.name() if s else "")
        self._card_anchor = None
        self._place_card()

    def on_card_decided(self, rid, decision):
        req = self.pending.pop(rid, None)
        if decision is None:
            PENDING.resolve(rid, None)
        else:
            PENDING.resolve(rid, {"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                                                         "decision": decision}})
            self.stats["approvals"] = self.stats.get("approvals", 0) + 1
            self._save_stats()
            s = self.tracker.sessions.get(req["sid"]) if req else None
            allowed = decision.get("behavior") == "allow"
            if s is not None and s.state == "waiting":
                if allowed:
                    rp = (req or {}).get("payload") or {}
                    kind, text, _ = describe_tool(rp.get("tool_name") or "", rp.get("tool_input"))
                    s.state = "working"
                    s.kind = kind if kind != "waiting" else "working"
                    if text:
                        s.activity = text
                else:
                    s.state = "thinking"
                    s.kind = "thinking"
                s.waiting_for = ""
        self._show_next_card()
        if decision is not None and not self.card.isVisible():
            allowed = decision.get("behavior") == "allow"
            self.base_state = self._derived_base() or "idle"
            self.play_once("patted" if allowed else "wave", "好嘞，放行" if allowed else "好，不让它做", hold_ms=1800)
        self._refresh_views()

    def on_permission_gone(self, rid, why):
        if self.pending.pop(rid, None) is None:
            return
        # 你在终端或桌面版里先点了，或者等太久交回去了
        if self.card.rid == rid:
            self.card.clear()
        self._show_next_card()
        s_waiting = self.tracker.waiting()
        if why == "timeout" and not self.dnd and not self.card.isVisible():
            self.say("等太久了，交回窗口里让你点", 3500)
        elif not s_waiting:
            self._sync_derived_state(reset_to_idle=True)
        self._refresh_views()

    def _clear_stale_cards(self, p):
        """会话已经往下走了（工具跑完了、这一轮结束了），说明你在别处点过了，卡片就收起来。"""
        if not self.pending:
            return
        ev = p.get("hook_event_name")
        sid = p.get("session_id")
        changed = False
        for rid, req in list(self.pending.items()):
            if req["sid"] != sid:
                continue
            rp = req["payload"]
            same_tool = rp.get("tool_name") == p.get("tool_name") and rp.get("tool_input") == p.get("tool_input")
            if ev in ("Stop", "StopFailure", "UserPromptSubmit", "SessionEnd") or \
                    (ev in ("PostToolUse", "PostToolUseFailure") and same_tool):
                PENDING.resolve(rid, None)
                self.pending.pop(rid, None)
                if self.card.rid == rid:
                    self.card.clear()
                changed = True
        if changed:
            self._show_next_card()

    def _drop_cards(self, sid=None):
        for rid, req in list(self.pending.items()):
            if sid is None or req["sid"] == sid:
                PENDING.resolve(rid, None)
                self.pending.pop(rid, None)
                if self.card.rid == rid:
                    self.card.clear()
        self._show_next_card()

    def _place_card(self):
        if not self.card.isVisible():
            return
        rect = self.screen_rect()
        cw, ch = self.card.width(), self.card.height()
        head = self.ay - self.sprite_h() - 4 - (34 if self.hud.isVisible() else 0)
        x = self.ax - cw / 2
        y = head - ch
        if y < rect.top() + 4:                  # 头顶放不下就放旁边
            y = self.ay - self.sprite_h() / 2 - ch / 2
            x = self.ax + self.sprite_w() / 2 + 6
            if x + cw > rect.right():
                x = self.ax - self.sprite_w() / 2 - 6 - cw
        x = clamp(x, rect.left() + 4, rect.right() - cw - 4)
        y = clamp(y, rect.top() + 4, rect.bottom() - ch - 4)
        self.card.move(int(x), int(y))
        self._card_anchor = (self.ax, self.ay, ch)

    def focus_session(self, sid):
        s = self.tracker.sessions.get(sid)
        if s is None:
            return False
        hwnd, title = winutil.session_window(s.pids)
        if not hwnd and s.provider == 'codex':
            hwnd, title = winutil.provider_window('codex')
        if hwnd and winutil.focus_window(hwnd):
            s.window_title = title
            s.unseen = False
            self._refresh_views()
            return True
        self.say("没找到它的窗口…", 2500)
        return False

    # ==================================================================
    # 额度和用量
    # ==================================================================

    # ---------------- 额度来源插件 ----------------

    def rebuild_providers(self):
        """按设置重新建一遍提供方（加了 / 删了 Antigravity、DeepSeek、自定义接口之后调用）。"""
        for p in self.providers.values():
            try:
                p.stop()
            except Exception:
                pass
            for sig, slot in ((p.alert, self._provider_alert), (p.changed, self._sync_extra_hud)):
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
            try:
                p.deleteLater()
            except Exception:
                pass
        ctx = quota_providers.Context(hub=self.usage, codex=self.codex, settings=self.settings,
                                      secrets=self.secrets)
        self.providers = quota_providers.build(ctx)
        for p in self.providers.values():
            p.alert.connect(self._provider_alert)
            if p.kind not in ("claude", "codex"):
                p.changed.connect(self._sync_extra_hud)
            p.start()
        if getattr(self, "strip", None) is not None:
            self.strip.bind_providers()
            self.strip.refresh(force=True)
            self.strip.apply_visibility()
        self._sync_extra_hud()
        if getattr(self, "panel", None) is not None and hasattr(self.panel, "bind_providers"):
            self.panel.bind_providers()

    def _sync_extra_hud(self):
        """把非 Claude/Codex 提供方的状态同步到头顶血条和托盘提示。"""
        now = time.time()
        extra = [p.state(now) for p in self.providers.values() if p.kind not in ("claude", "codex")]
        self.hud.set_extra_providers(extra)
        self._update_tray(force_tip=True)

    def set_proxy_url(self, url):
        normalized = set_proxy(url)
        self.settings.setValue("proxy_url", normalized)
        return normalized

    def set_alert_prefs(self, low_pct, refill_alerts):
        self.settings.setValue("quota_alert_low_pct", float(low_pct))
        self.settings.setValue("quota_refill_alerts", bool(refill_alerts))
        for p in self.providers.values():
            if hasattr(p, "apply_alert_settings"):
                p.apply_alert_settings(self.settings)

    def provider_configs(self):
        return quota_providers.provider_configs(self.settings)

    def save_provider_configs(self, conf):
        quota_providers.save_provider_configs(self.settings, conf)
        self.rebuild_providers()

    def _provider_alert(self, text):
        if self.quota_alerts_on and not self.dnd:
            if "回满" in text or "刷新" in text:
                self.play_once("cheer", text, hold_ms=5500)
            else:
                self.say(text, 6000)

    def open_provider_page(self, page, pid=""):
        self.open_panel(force_show=True)
        if self.panel is None:
            return
        if page in ("claude", "codex"):
            self.panel.navigate(page, "quota")
        else:
            self.panel.show_providers(pid)

    def set_daily_budget(self, amount):
        val = max(0.0, float(amount or 0.0))
        self.daily_budget_usd = val
        self.settings.setValue("daily_budget_usd", val)
        if val <= 0:
            self._budget_alert_day = ""
        else:
            self._check_daily_budget()
        return val

    def _check_daily_budget(self):
        limit = float(getattr(self, "daily_budget_usd", 0.0) or 0.0)
        if limit <= 0 or not self.quota_alerts_on or self.dnd:
            return
        today = self._today()
        if self._budget_alert_day == today:
            return
        try:
            from .unified_stats import build_unified_stats
            uni = build_unified_stats(
                claude_local=getattr(self.usage, "local", None),
                codex_local=getattr(self.codex, "local", None) if getattr(self, "codex", None) is not None else None,
                sync_store=getattr(self, "sync_store", None),
                gemini_local=getattr(self, "gemini_local", None),
                local_agents=getattr(self, "local_agents", None),
                webhook_usage=getattr(self, "webhook_usage", None),
                range_key="r1",
                trend_days=1,
            )
            _, today_cost = uni["today_totals"]
        except Exception:
            return
        if today_cost >= limit:
            self._budget_alert_day = today
            self.play_once(
                "alarmed",
                f"今日估算花费 {fmt_money(today_cost)} 已达预算 {fmt_money(limit)}",
                hold_ms=6500,
            )

    def refresh_gemini_local(self, force=False):
        """后台零配置扫描本机多 Agent 日志（Gemini CLI / OpenCode / Cline & Roo），不阻塞 UI。"""
        now = time.time()
        if self._gemini_scanning:
            return
        if not force and self._gemini_scan_at and now - self._gemini_scan_at < 240:
            return
        self._gemini_scanning = True
        self._gemini_scan_at = now

        def _work():
            try:
                all_snaps = agent_stats.scan_all_local_agents()
            except Exception:
                all_snaps = {"gemini_cli": {"ready": True, "at": time.time(), "found": False, "days": {}, "sessions": []}}
            self.local_agents = all_snaps
            self.gemini_local = all_snaps.get("gemini_cli") or {"ready": True, "at": time.time(), "found": False, "days": {}, "sessions": []}
            self._gemini_scanning = False
            QTimer.singleShot(0, self._on_extra_usage_updated)

        threading.Thread(target=_work, daemon=True).start()

    def _on_extra_usage_updated(self):
        if getattr(self, "panel", None) is not None and self.panel.isVisible():
            self.panel.refresh()
        if getattr(self, "strip", None) is not None:
            self.strip.refresh()

    def on_agent_event(self, data):
        """处理任意外部 Agent 通过 POST /agent/event 或 CLI 发来的状态与用量事件。"""
        if not isinstance(data, dict):
            return
        now = time.time()
        raw_agent = str(data.get("agent") or "custom_agent").strip() or "custom_agent"
        aid = raw_agent.lower().replace(" ", "_")
        meta = agent_stats.AGENT_META.get(aid, (raw_agent, "🔌", (184, 140, 242)))
        agent_name = str(data.get("name") or meta[0]).strip() or meta[0]
        state = str(data.get("state") or "working").strip().lower()
        title = str(data.get("title") or data.get("message") or "").strip()

        # 记录可选的 Token / 费用用量
        tok = data.get("tokens") or 0
        cost = data.get("cost") or 0.0
        model = str(data.get("model") or "").strip()
        project = str(data.get("project") or "").strip()
        if agent_stats.record_webhook_usage(aid, tokens=tok, cost=cost, model=model, project=project, title=title, now=now):
            self.webhook_usage = agent_stats.load_webhook_usage()
            self._webhook_usage_at = now
            self._check_daily_budget()

        # 联动 Hanaki 动画与气泡（不抢占更高优先级的权限审批卡片）
        self._last_event_at = now
        self._claude_at = now
        state_map = {
            "thinking": ("thinking", "在思考中…", "base"),
            "working": ("working", "正在执行任务…", "base"),
            "running": ("working", "正在运行中…", "base"),
            "waiting": ("waiting", "在等你确认", "base"),
            "done": ("done", "处理完成啦", "once"),
            "success": ("done", "处理完成啦", "once"),
            "failed": ("alarmed", "执行出错了", "once"),
            "error": ("alarmed", "执行出错了", "once"),
            "idle": ("idle", "已空闲", "base"),
        }
        pet_state, default_msg, kind = state_map.get(state, ("working", "有新动态", "base"))
        msg = default_msg if self.privacy else (clip(title, 34) if title else default_msg)
        bubble = "" if (self.dnd or self.card.isVisible()) else f"[{clip(agent_name, 12)}] {msg}"
        if not self.pending:
            if kind == "once":
                self.base_state = self._derived_base() or "idle"
                self.play_once(pet_state, bubble, hold_ms=3400)
            else:
                self._overlay_until = 0.0
                self.set_base_state(pet_state, bubble, bubble_ms=4200)
        if state == "waiting":
            self.jump_cooldown = 0.0
            self._beep("waiting")
        elif state in ("done", "success"):
            self._beep("done")
        self._on_extra_usage_updated()
        self._refresh_views()

    def install_gemini_cli_hooks(self):
        ok, path = agent_stats.install_gemini_hooks(port=self.port)
        if ok:
            self.play_once("cheer", "Gemini CLI 已自动接入啦！", hold_ms=3600)
        return ok, path

    def uninstall_gemini_cli_hooks(self):
        return agent_stats.uninstall_gemini_hooks()

    def install_cursor_hooks(self):
        ok, path = agent_stats.install_cursor_hooks(port=self.port)
        if ok:
            self.play_once("cheer", "Cursor 已自动接入啦！", hold_ms=3600)
        return ok, path

    def uninstall_cursor_hooks(self):
        return agent_stats.uninstall_cursor_hooks()

    def send_test_agent_event(self, kind="gemini_cli"):
        aid = "custom_agent" if kind in ("webhook", "cli") else str(kind or "gemini_cli")
        meta = agent_stats.AGENT_META.get(aid, (aid, "🔌", (184, 140, 242)))
        self.on_agent_event({
            "agent": aid,
            "state": "done",
            "title": f"{meta[0]} 联动测试成功！",
        })

    def _strip_stats_snapshot(self):
        """给顶部 / 边缘额度栏提供今日与本月汇总、运行中会话、速率、套餐与耗尽预测。"""
        from .unified_stats import build_unified_stats
        now = time.time()
        c_loc = getattr(self.usage, "local", None)
        x_loc = getattr(self.codex, "local", None) if getattr(self, "codex", None) is not None else None
        sync_st = getattr(self, "sync_store", None)
        uni = build_unified_stats(
            claude_local=c_loc, codex_local=x_loc, sync_store=sync_st,
            providers=getattr(self, "providers", None),
            gemini_local=getattr(self, "gemini_local", None),
            local_agents=getattr(self, "local_agents", None),
            webhook_usage=getattr(self, "webhook_usage", None),
            range_key="r1", trend_days=7,
        )
        today_tok, today_cost = uni["today_totals"]
        month_tok, month_cost = uni["month_totals"]

        sessions = []
        running = 0
        active_icons = []
        tok_s = 0.0
        privacy = bool(getattr(self, "privacy", False))
        tracker = getattr(self, "tracker", None)
        if tracker is not None:
            for s in tracker.ordered():
                active = s.state in ("working", "thinking", "waiting", "compacting")
                if active:
                    running += 1
                    ico = "◎" if s.provider == "codex" else "✳"
                    if ico not in active_icons:
                        active_icons.append(ico)
                ico = "◎" if s.provider == "codex" else "✳"
                title = ("Codex 会话" if s.provider == "codex" else "Claude 会话") if privacy else (s.name() or "会话")
                meta_bits = []
                if getattr(s, "model", ""):
                    meta_bits.append(str(s.model))
                if getattr(s, "subagents", 0):
                    meta_bits.append(f"{s.subagents} 子代理")
                age_s = max(0.0, now - float(getattr(s, "last_event_at", now) or now))
                meta_bits.append("刚刚" if age_s < 90 else (f"{int(age_s // 60)}m前" if age_s < 3600 else f"{int(age_s // 3600)}h前"))
                if s.provider == "codex":
                    stok = int((s.tokens or {}).get("total_tokens") or 0)
                else:
                    stok = int((getattr(self.usage.scanner, "sess", {}).get(s.id) or [0])[0]) if hasattr(self.usage, "scanner") else 0
                ctx = getattr(s, "context_pct", None)
                if active and getattr(s, "turn_started_at", None):
                    dt = max(1.0, now - s.turn_started_at)
                    turn_t = int(getattr(s, "turn_tokens", 0) or 0)
                    if turn_t > 0:
                        tok_s += turn_t / dt
                sessions.append({
                    "id": s.id,
                    "provider": s.provider,
                    "icon": ico,
                    "title": title,
                    "meta": " · ".join(meta_bits),
                    "tokens": stok,
                    "ctx_pct": ctx,
                    "active": active,
                })
        # 若没有活跃会话，补上今日最近高耗会话便于参考
        if not sessions:
            for s in (uni.get("sessions") or [])[:3]:
                sessions.append({
                    "id": s["id"],
                    "provider": s["provider"],
                    "icon": s["icon"],
                    "title": "会话" if privacy else s["title"],
                    "meta": "今日记录",
                    "tokens": s["tokens"],
                    "ctx_pct": None,
                    "active": False,
                })

        plans = {}
        c_plan = str((getattr(self.usage, "quota", None) or {}).get("plan") or "").strip()
        if c_plan:
            plans["claude"] = c_plan.capitalize()
        x_plan = str((getattr(getattr(self, "codex", None), "quota", None) or {}).get("plan") or "").strip()
        if x_plan:
            plans["codex"] = x_plan.capitalize()

        forecasts = {}
        try:
            five = self.usage.window("five_hour")
            week = self.usage.window("seven_day")
            if week is not None:
                weta = self.usage.predict("seven_day")
                wreset = week.get("resets_at")
                if week.get("used", 0) >= 100:
                    forecasts["claude"] = "⚠ 本周额度已耗尽"
                elif weta and wreset and weta < wreset - now:
                    forecasts["claude"] = f"⚠ 预计 {fmt_span(weta)} 用完"
                elif weta:
                    forecasts["claude"] = "✓ 够用到重置"
            elif five is not None:
                eta = self.usage.predict("five_hour")
                freset = five.get("resets_at")
                if eta and freset and eta < freset - now:
                    forecasts["claude"] = f"⚠ 预计 {fmt_span(eta)} 用完"
                elif eta:
                    forecasts["claude"] = "✓ 够用到重置"
        except Exception:
            pass

        return {
            "today_tokens": today_tok,
            "today_cost": today_cost,
            "month_tokens": month_tok,
            "month_cost": month_cost,
            "running_count": running,
            "active_icons": active_icons,
            "tok_s": tok_s,
            "sessions": sessions[:3],
            "plans": plans,
            "forecasts": forecasts,
        }

    def set_strip_on(self, on):
        self.strip.set_enabled(on)

    def open_panel(self, force_show=False, tab=None):
        from .panel import UsagePanel
        if self.panel is None:
            self.panel = UsagePanel(self.usage, self)
        if self.panel.isVisible() and not force_show and tab is None:
            self.panel.hide()
            return
        if tab is not None:
            self.panel.show_tab(tab)
        self.panel.show_near(self.frameGeometry())
        self.usage.refresh_quota()

    # ==================================================================
    # 多设备同步中心
    # ==================================================================

    def _sync_cost(self, model, tok, cw1h, speed):
        return cost_for_tokens(model, tok, cw1h, speed, self.usage.scanner.overrides)

    def _local_id_hashes(self):
        """本机已经算过的回复（哈希），别的电脑报上来的同一条不再算。"""
        out = set()
        for provider, seen in (("claude", self.usage.scanner.seen),
                               ("codex", getattr(getattr(self.codex, "stats", None), "seen", {}) or {})):
            for _ in range(3):
                try:
                    keys = list(seen)
                    break
                except RuntimeError:          # 后台线程正好在改，再试一次
                    keys = []
            cache = self._hash_cache.setdefault(provider, {})
            for k in keys:
                h = cache.get(k)
                if h is None:
                    h = cache[k] = sync_hub.id_hash(provider, k)
                out.add(h)
        return out

    def start_sync_hub(self, quiet=False):
        if self.sync is not None and self.sync.running:
            return True
        self._hash_cache = {}
        self.sync = sync_hub.SyncHub(self.sync_store, local_ids_fn=self._local_id_hashes,
                                     on_change=self.usage.remote_changed.emit)
        ok = self.sync.start()
        if not ok and not quiet:
            self.say(self.sync.error, 6000)
        return ok

    def set_sync_hub(self, on, show_dialog=False):
        self.sync_hub_on = bool(on)
        self.settings.setValue("sync_hub", self.sync_hub_on)
        if on:
            if self.start_sync_hub() and show_dialog:
                self.show_sync_info()
        elif self.sync is not None:
            self.sync.stop()
            self.sync = None
        if self.panel is not None and self.panel.isVisible():
            self.panel.refresh()

    def sync_pairing_code(self):
        """生成主电脑的一键配对码：`http://<首选IP>:<端口> | <密钥>`。"""
        if self.sync is None or not self.sync.running:
            return ""
        addrs = sync_hub.local_addresses()
        if not addrs:
            return ""
        return f"http://{addrs[0][0]}:{self.sync.port} | {self.sync.secret}"

    def sync_info_text(self):
        if self.sync is None or not self.sync.running:
            return "同步中心没开。打开面板 ⇄ 多设备页开启「主电脑接收同步」。"
        addrs = sync_hub.local_addresses()
        lines = ["在另一台电脑打开桌宠 ⇄ 多设备页，直接粘贴「配对码」或填下面两样（无需命令行）："]
        if addrs:
            lines.append("同步中心地址：")
            for addr, kind in addrs:
                lines.append(f"    {addr}:{self.sync.port}    （{kind}）")
        else:
            lines.append(f"没找到局域网 / Tailscale 地址；端口是 {self.sync.port}")
        lines.append("密钥：")
        lines.append("    " + self.sync.secret)
        lines.append("")
        lines.append("如另一台电脑没有开桌面版桌宠，也可运行 tools\\agent.bat 上报。")
        lines.append("密钥只存在本机 data\\sync_secret.txt，仅接受局域网 / Tailscale 连接。")
        return "\n".join(lines)

    def show_sync_info(self):
        from PySide6.QtWidgets import QMessageBox
        box = QMessageBox(QMessageBox.Information, "多设备同步", self.sync_info_text())
        box.setTextInteractionFlags(Qt.TextSelectableByMouse)
        copy_pair = box.addButton("📋 复制配对码", QMessageBox.ActionRole)
        copy_key = box.addButton("仅复制密钥", QMessageBox.ActionRole)
        box.addButton("关闭", QMessageBox.AcceptRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is copy_pair and self.sync is not None:
            code = self.sync_pairing_code() or self.sync.secret
            QApplication.clipboard().setText(code)
            self.say("已复制配对码，在另一台电脑 ⇄ 多设备页直接粘贴即可", 4500)
        elif clicked is copy_key and self.sync is not None:
            QApplication.clipboard().setText(self.sync.secret)

    def rotate_sync_secret(self):
        if self.sync is None or not self.sync.running:
            return
        self.sync.rotate_secret()
        self.say("换好新密钥了，请复制新配对码到另一台电脑", 5000)
        if self.panel is not None and self.panel.isVisible():
            self.panel.refresh()

    def _on_sync_agent_status_bg(self, _snap):
        # 后台线程安全地通知主线程刷新多设备页
        QTimer.singleShot(0, self._refresh_devices_ui)

    def _refresh_devices_ui(self):
        if self.panel is not None and self.panel.isVisible():
            if hasattr(self.panel, "devices_page"):
                self.panel.devices_page._sig = None
            self.panel.refresh()

    def sync_agent_config(self):
        from . import agent as sync_agent_mod
        return sync_agent_mod.load_config()

    def sync_agent_status(self):
        w = getattr(self, "sync_agent", None)
        return w.status() if w is not None else {"running": False, "state": "idle", "message": "未开启", "last_ok": 0.0, "last_sent": 0, "hub": ""}

    def configure_sync_agent(self, hub, secret, name="", enabled=True, send_titles=True):
        """在应用内保存并启动/停止本机向主电脑的上报，无需 agent.bat。"""
        from . import agent as sync_agent_mod
        norm = sync_agent_mod.normalize_hub(hub)
        sec = str(secret or "").strip()
        if enabled and (not norm or not sec):
            return False, "请先填写主电脑地址和密钥（或直接粘贴配对码）"
        cfg = sync_agent_mod.save_config(norm, sec, name=name, enabled=enabled, send_titles=send_titles)
        if enabled:
            self.sync_agent.start(cfg)
            msg = f"已保存并开始同步到 {cfg['hub']}"
            self.say(msg, 4500)
        else:
            self.sync_agent.stop()
            msg = "已停止向主电脑上报"
            self.say(msg, 3500)
        self._refresh_devices_ui()
        return True, msg

    def stop_sync_agent(self):
        cfg = self.sync_agent_config()
        return self.configure_sync_agent(
            cfg.get("hub", ""), cfg.get("secret", ""),
            name=cfg.get("name", ""), enabled=False,
            send_titles=bool(cfg.get("send_titles", True)),
        )

    def sync_agent_now(self):
        if self.sync_agent.trigger_now():
            self.say("正在立即向主电脑同步…", 3000)
            return True
        cfg = self.sync_agent_config()
        if cfg.get("hub") and cfg.get("secret"):
            cfg["enabled"] = True
            from . import agent as sync_agent_mod
            sync_agent_mod.save_config(
                cfg["hub"], cfg["secret"], name=cfg.get("name", ""),
                enabled=True, send_titles=bool(cfg.get("send_titles", True)),
            )
            self.sync_agent.start(cfg)
            return True
        return False

    def open_devices_page(self):
        self.open_panel(force_show=True, tab="devices")

    def on_quota(self):
        five = self.usage.window("five_hour")
        week = self.usage.window("seven_day")
        stale = bool(self.usage.quota_error) or self.usage.quota_age() > 20 * 60
        note = self.usage.hud_note() or self.usage.error_short() or "额度 ?"
        self.hud.set_quota(
            five=five["used"] if five else None,
            five_reset=five.get("resets_at") if five else None,
            week=week["used"] if week else None,
            stale=stale,
            note=note,
            tip=self.usage.tooltip(),
            after_reset=bool(five and five.get("after_reset")),
        )
        self._check_quota_alerts(five, week)
        self._update_tray(force_tip=True)
        STATUS["usage"] = self.usage.cli_summary()

    def on_local_usage(self):
        STATUS["usage"] = self.usage.cli_summary()
        self.hud.set_claude_tip(self.usage.tooltip())
        self._check_daily_budget()

    def on_turn_cost(self, sid, info):
        s = self.tracker.sessions.get(sid)
        cost = float(info.get("cost") or 0.0)
        tokens = int(info.get("tokens") or 0)
        if s is not None:
            s.turn_cost = cost
            apply_turn_extras(s, info)
        if tokens <= 0 or self.dnd or not self.bubble_on:
            return
        parts = [f"本轮 {fmt_tokens(tokens)} tokens", f"≈{fmt_money(cost)}"]
        per = self.usage.cost_per_percent()
        if per:
            parts.append(f"约占 5h 额度 {cost / per:.1f}%")
        sub = " · ".join(parts)
        now = time.time()
        if self.bubble.isVisible() and now - self._done_at < 9:
            self.bubble.set_sub(sub, extend_ms=2500)
            self._place_bubble()
        elif now - self._done_at < 20 and not self.card.isVisible():
            name = f"[{clip(s.name(), 12)}] " if (s is not None and len(self.tracker.sessions) > 1) else ""
            self.say(name + "这一轮算完账了", 4500, sub=sub)

    def _check_quota_alerts(self, five, week):
        quiet = time.time() - self._started_at < 20      # 刚启动先记个底，别一上来就念叨
        for key, win, steps in (("five_hour", five, (50, 80, 95, 100)), ("seven_day", week, (75, 90, 100))):
            if win is None:
                continue
            used = win["used"]
            reset = win.get("resets_at") or 0
            prev = self._last_quota.get(key)
            self._last_quota[key] = (used, reset)
            level = sum(1 for t in steps if used >= t)
            if prev is not None:
                pu, pr = prev
                if (reset and pr and reset - pr > 1800) or pu - used >= 20:
                    self._quota_marks[key] = level          # 窗口刷新了
                    if key == "five_hour" and pu >= 30 and not quiet and self.quota_alerts_on and not self.dnd:
                        self.play_once("cheer", "5 小时额度刷新啦，满血复活！")
                    continue
            if key not in self._quota_marks or quiet:
                self._quota_marks[key] = level
                continue
            if level > self._quota_marks[key]:
                self._quota_marks[key] = level
                if self.quota_alerts_on and not self.dnd:
                    self._announce_quota(key, win)
        # 刚启动的时候报一次还剩多少
        if (not self._greeted_quota and five is not None and not self.usage.quota_error
                and self.usage.quota_age() < 120):
            self._greeted_quota = True
            if self.quota_alerts_on and not self.dnd and time.time() - self._started_at < 60:
                msg = f"5 小时额度还剩 {max(0, 100 - five['used']):.0f}%"
                if week is not None:
                    msg += f"，本周还剩 {max(0, 100 - week['used']):.0f}%"
                QTimer.singleShot(2600, lambda m=msg: self.say(m, 4500))

    def _announce_quota(self, key, win):
        used = win["used"]
        remain = max(0.0, 100.0 - used)
        reset = win.get("resets_at")
        now = time.time()
        when = fmt_clock(reset) if reset else "下次"
        if key == "five_hour":
            if used >= 100:
                text, state = f"5 小时额度用完了，{fmt_span(reset - now) if reset else '等'}后恢复", "exhausted"
            elif used >= 95:
                text, state = f"5 小时额度快见底了，只剩 {remain:.0f}%！", "alarmed"
            elif used >= 80:
                text, state = f"5 小时额度只剩 {remain:.0f}% 了，{when} 重置", "alarmed"
                eta = self.usage.predict("five_hour")
                if eta and reset and eta < reset - now:
                    text += f"，照这速度 {fmt_span(eta)} 就用完"
            else:
                text, state = f"5 小时额度用掉一半了，{when} 重置", "wave"
        else:
            if used >= 100:
                text, state = f"本周额度用完了，{when} 恢复", "exhausted"
            elif used >= 90:
                text, state = f"本周额度只剩 {remain:.0f}% 了，省着点用", "alarmed"
            else:
                text, state = f"本周额度已经用了 {used:.0f}%，{when} 重置", "wave"
        self.play_once(state, text, hold_ms=6000)

    # ==================================================================
    # 每帧
    # ==================================================================

    def _refresh_frame(self):
        pix = self.anim.frame()
        if not pix.isNull():
            self._pix = pix
            self._pw = pix.width()
            self._ph = pix.height()
        else:
            size = self.anim.frame_size()
            self._pw = max(1, size.width())
            self._ph = max(1, size.height())

    def _update_visual(self):
        """决定这一帧到底播哪个 gif。

        只有在待机溜达或跟随鼠标时才切走路动画；干活、思考、等确认、打盹、一次性动作都不被走路盖掉。
        """
        state_gif = STATES[self.state]["gif"]
        gif = state_gif
        self._flip = not STATES[self.state].get("directional", False)

        moving = abs(self._speed_x) > MOVE_ART_SPEED
        walk_ok = self.follow_on or self.base_state == "idle"
        if (self.use_walk_art and moving and walk_ok and not self._dragging
                and not self._overlay_until):
            walk = WALK_STATES[1 if self._speed_x > 0 else -1]
            gif = STATES[walk]["gif"]
            self._flip = False

        if gif != self.anim.current_file:
            self.anim.play(gif)
            self._refresh_frame()
            self._resize_to_frame()

    def tick(self):
        now = time.time()
        dt = clamp(now - self._last_tick, 0.001, 0.05)
        self._last_tick = now
        prev_ax = self.ax
        self._refresh_frame()

        # 一次性动作播完了就回常驻
        if self._overlay_until and now >= self._overlay_until:
            self._overlay_until = 0.0
            self._apply_state(self.base_state)

        if now - self._last_sweep >= 1.0:
            self._last_sweep = now
            self._sweep(now)
            # 额度到点重置了：马上把血条改成"已重置，等刷新"，不用等下一次拉数据
            five_reset = self.hud.five_reset
            if five_reset and five_reset < now and not getattr(self.hud, "after_reset", False):
                self.on_quota()

        self._poll_focus(now)
        if self.ambient_on:
            self._poll_ambient(now)

        if self._dragging:
            self._update_drag()
        elif self.flying:
            self._step_physics(dt)
        else:
            self._step_walk(dt, now)

        # 真实的水平速度，用来决定放不放走路动作
        raw = (self.ax - prev_ax) / dt
        self._speed_x += (raw - self._speed_x) * min(1.0, dt * 12.0)

        self._settle_visuals(dt)
        self._update_visual()
        self._sync_geometry()
        pix_key = self._pix.cacheKey() if not self._pix.isNull() else 0
        paint_sig = (pix_key, self.anchor_in_window(), round(self.lean, 3), round(self.squash, 3),
                     self.facing, self._flip)
        if paint_sig != self._paint_sig:
            self._paint_sig = paint_sig
            self.update()
        self._place_hud(now)
        if self.bubble.isVisible():
            self._place_bubble()
        if self.card.isVisible() and self._card_anchor is not None:
            ax, ay, ch = self._card_anchor
            if abs(self.ax - ax) > 30 or abs(self.ay - ay) > 30 or ch != self.card.height():
                self._place_card()

    def _sweep(self, now):
        """一秒一次：整理会话、决定常驻表情、打盹、跨天清零、救回跑丢的桌宠。"""
        if self._today() != self._stats_day:
            self._stats_day = self._today()
            self.stats = {}
            self._save_stats()
        self.tracker.cleanup(self.idle_cleanup_min * 60, now)
        if now - getattr(self, "_status_files_at", 0) > 5:
            # hook 漏掉的"等你确认"，从 Claude Code 自己的状态文件里补上
            self._status_files_at = now
            try:
                pending = {r["sid"] for r in self.pending.values()}
                if cc_status.apply_statuses(self.tracker, cc_status.read_statuses(), pending, now):
                    self._refresh_views()
            except Exception:
                pass
        for wid, w in list(self.widgets.items()):
            if w["ttl"] and now - w["at"] > w["ttl"]:
                del self.widgets[wid]

        derived = self._derived_base()
        if derived:
            if derived != self.base_state and not self._dragging:
                self.base_state = derived
                if not self._overlay_until:
                    self._apply_state(derived)
            elif self.state != self.base_state and not self._dragging and not self._overlay_until:
                self._apply_state(self.base_state)
        else:
            # 长时间没事件，回到待机；再久一点就打盹
            quiet = now - self._last_event_at
            if self.base_state not in ("idle", "sleeping"):
                if quiet > IDLE_RESET_S or (self.base_state in ("waiting",) and not self.pending):
                    self.base_state = "idle"
                    if not self._overlay_until:
                        self._apply_state("idle")
            elif quiet > SLEEP_AFTER_S and now - self._last_touch_at > SLEEP_AFTER_S:
                if self.base_state != "sleeping":
                    self.base_state = "sleeping"
                    if not self._overlay_until:
                        self._apply_state("sleeping")

        if now - getattr(self, "_gemini_scan_at", 0.0) > 300:
            self.refresh_gemini_local()
        if now - self._last_rescue > 2.0:
            self._last_rescue = now
            self._rescue_if_offscreen()
        STATUS["geom"] = [self.x(), self.y(), self.width(), self.height()]
        self._update_tray()
        STATUS["sessions"] = self.tracker.snapshot(self.privacy)

    def _refresh_views(self):
        self._update_tray(force_tip=True)
        STATUS["sessions"] = self.tracker.snapshot(self.privacy)

    def _rescue_if_offscreen(self):
        if self._dragging or self.flying:
            return
        pt = QPoint(int(self.ax), int(self.ay - self.sprite_h() / 2))
        if QGuiApplication.screenAt(pt) is None:
            self.reset_position()
            self.say("刚才跑出屏幕了，我回来啦", 3000)

    def is_quiet_now(self, now=None):
        from . import dialogue
        hour = time.localtime(now).tm_hour if now is not None else time.localtime().tm_hour
        return dialogue.is_in_quiet_hours(
            hour=hour,
            enabled=bool(getattr(self, "quiet_hours_on", False)),
            start_hour=int(getattr(self, "quiet_start_hour", 23)),
            end_hour=int(getattr(self, "quiet_end_hour", 8)),
        )

    def _beep(self, kind):
        if not self.sound_on or self.dnd or self.is_quiet_now() or not sys.platform.startswith("win"):
            return
        try:
            import winsound
            custom = self.sound_waiting_path if kind == "waiting" else self.sound_done_path
            if custom and os.path.isfile(custom):
                winsound.PlaySound(custom, winsound.SND_FILENAME | winsound.SND_ASYNC)
                return
            winsound.MessageBeep(0x40 if kind == "waiting" else 0x0)
        except Exception:
            pass

    def test_sound(self, kind="done"):
        if not sys.platform.startswith("win"):
            self.say("提示音仅在 Windows 系统播放", 3000)
            return
        try:
            import winsound
            custom = self.sound_waiting_path if kind == "waiting" else self.sound_done_path
            if custom and os.path.isfile(custom):
                winsound.PlaySound(custom, winsound.SND_FILENAME | winsound.SND_ASYNC)
                return
            winsound.MessageBeep(0x40 if kind == "waiting" else 0x0)
        except Exception:
            pass

    def choose_custom_sound(self, kind="done"):
        title = "选择等待审批提示音 (.wav)" if kind == "waiting" else "选择任务完成提示音 (.wav)"
        path, _ = QFileDialog.getOpenFileName(self.panel or self, title, "", "WAV 音频 (*.wav)")
        if not path:
            return False
        if kind == "waiting":
            self.sound_waiting_path = path
            self.settings.setValue("sound_waiting_path", path)
        else:
            self.sound_done_path = path
            self.settings.setValue("sound_done_path", path)
        self.test_sound(kind)
        if self.panel is not None:
            self.panel.refresh()
        return True

    def clear_custom_sound(self, kind="done"):
        if kind == "waiting":
            self.sound_waiting_path = ""
            self.settings.setValue("sound_waiting_path", "")
        else:
            self.sound_done_path = ""
            self.settings.setValue("sound_done_path", "")
        if self.panel is not None:
            self.panel.refresh()

    def set_quiet_hours(self, enabled=None, start_hour=None, end_hour=None):
        if enabled is not None:
            self.quiet_hours_on = bool(enabled)
            self.settings.setValue("quiet_hours_on", self.quiet_hours_on)
        if start_hour is not None:
            self.quiet_start_hour = int(start_hour) % 24
            self.settings.setValue("quiet_start_hour", self.quiet_start_hour)
        if end_hour is not None:
            self.quiet_end_hour = int(end_hour) % 24
            self.settings.setValue("quiet_end_hour", self.quiet_end_hour)
        if self.panel is not None:
            self.panel.refresh()

    def set_dialogue_pack(self, pack_id):
        pid = str(pack_id or "default").strip().lower()
        self.dialogue_pack = pid
        self.settings.setValue("dialogue_pack", pid)
        sample = self._resolve_dialogue(event_name="wave", state_name="wave", default_bubble="台词性格已切换~")
        self.play_once("wave", sample, hold_ms=2600)
        if self.panel is not None:
            self.panel.refresh()

    def import_dialogue_pack_interactive(self):
        from PySide6.QtWidgets import QMessageBox
        from . import dialogue
        path, _ = QFileDialog.getOpenFileName(self.panel or self, "导入自定义台词包 JSON", "", "JSON 文件 (*.json)")
        if not path:
            return False
        try:
            raw = load_json(path, None)
            count = dialogue.save_custom_pack(raw)
        except Exception as exc:
            QMessageBox.warning(self.panel or self, "导入失败", f"自定义台词包无效：{exc}")
            return False
        self.set_dialogue_pack("custom")
        self.say(f"已导入自定义台词包（{count} 条台词）", 4000)
        return True

    def export_dialogue_template_interactive(self):
        from . import dialogue
        path, _ = QFileDialog.getSaveFileName(self.panel or self, "导出台词包模板", "hanaki-dialogue-template.json", "JSON 文件 (*.json)")
        if not path:
            return False
        if not path.lower().endswith(".json"):
            path += ".json"
        dialogue.export_dialogue_template(path)
        self.say("已导出台词包模板，修改后点「导入 JSON」即可生效", 4500)
        return True

    # ==================================================================
    # 本地感知：不靠 Claude Code，只看你在不在、电脑忙不忙
    # ==================================================================

    def _claude_active(self, now):
        """Claude Code 刚才有动静吗？有的话本地感知先让路。"""
        return (now - self._claude_at) < CLAUDE_HOLD_S or bool(self.tracker.busy())

    def _poll_ambient(self, now):
        for signal in self.ambient.poll(now):
            event = AMBIENT_MAP.get(signal)
            if event is None:
                continue

            # 久坐和深夜是提醒，什么时候都可以说（勿扰或定时静音时段除外）
            if event in ("stretch", "late"):
                if event == "stretch" and not self.sit_reminder_on:
                    continue
                if self._dragging or self.dnd or self.is_quiet_now(now):
                    continue
                self.trigger(event, {}, from_hook=False)
                continue

            # 剩下的是状态类，专注模式和 Claude Code 优先
            if self.focus_on or self._claude_active(now) or self.pending:
                continue
            self.trigger(event, {}, from_hook=False)

    # ==================================================================
    # 专注模式：一个不需要任何 AI 的番茄钟
    # ==================================================================

    def start_focus(self, minutes):
        self.focus_minutes = int(minutes)
        self.settings.setValue("focus_minutes", self.focus_minutes)
        self.focus_on = True
        self.focus_phase = "work"
        self.focus_end = time.time() + self.focus_minutes * 60
        self._overlay_until = 0.0
        self.set_base_state("working", f"专注 {self.focus_minutes} 分钟，开始")

    def stop_focus(self):
        if not self.focus_on:
            return
        self.focus_on = False
        self.focus_end = 0.0
        self._overlay_until = 0.0
        self.set_base_state("idle", "专注结束")

    def _poll_focus(self, now):
        if not self.focus_on or now < self.focus_end:
            return
        if self.focus_phase == "work":
            self.focus_phase = "rest"
            self.focus_end = now + FOCUS_REST_MIN * 60
            self.base_state = "resting"
            self.play_once("done", f"{self.focus_minutes} 分钟到了，歇 {FOCUS_REST_MIN} 分钟")
        else:
            self.focus_phase = "work"
            self.focus_end = now + self.focus_minutes * 60
            self._overlay_until = 0.0
            self.set_base_state("working", "继续干活")

    def focus_left_text(self):
        if not self.focus_on:
            return ""
        left = max(0, int(self.focus_end - time.time()))
        word = "专注" if self.focus_phase == "work" else "休息"
        return f"（{word}还剩 {left // 60} 分 {left % 60} 秒）"

    # ---------------- 物理 ----------------

    def _step_physics(self, dt):
        rect = self.screen_rect()
        self.vy += GRAVITY * dt
        self.vx *= AIR_DRAG ** dt

        self.ax += self.vx * dt
        self.ay += self.vy * dt

        half = self.sprite_w() / 2
        left = rect.left() + half
        right = rect.right() - half
        floor = rect.bottom() - 2
        ceil = rect.top() + self.sprite_h()

        if self.ax < left:
            self.ax = left
            self.vx = abs(self.vx) * WALL_BOUNCE
        elif self.ax > right:
            self.ax = right
            self.vx = -abs(self.vx) * WALL_BOUNCE

        if self.ay < ceil:
            self.ay = ceil
            self.vy = abs(self.vy) * WALL_BOUNCE

        if self.ay >= floor:
            self.ay = floor
            if self.vy > 240:
                self.squash = 0.8           # 落地压扁一下
            self.vy = -abs(self.vy) * BOUNCE
            self.vx *= 0.72
            if abs(self.vy) < SETTLE_SPEED and abs(self.vx) < SETTLE_SPEED:
                self._land()

        if abs(self.vx) > 12:
            self.facing = 1 if self.vx > 0 else -1

    def _land(self):
        self.flying = False
        self.vx = 0.0
        self.vy = 0.0
        self.walk_target = None
        self.rest_until = time.time() + random.uniform(1.2, 2.4)
        self._save_position()
        if not self._overlay_until:
            self.play_once("landed")

    # ---------------- 走动 ----------------

    def can_wander(self):
        """只有待机、没播一次性动作且没弹窗卡片时才自己溜达，干活/思考/等确认/打盹时老实待着。"""
        return (self.wander_on and self.base_state == "idle"
                and not self._overlay_until and not self.card.isVisible())

    def _step_walk(self, dt, now):
        rect = self.screen_rect()
        half = self.sprite_w() / 2
        holding = self.card.isVisible()          # 有卡片等你点的时候站着别动

        if self.follow_on and not holding:
            cursor = QCursor.pos()
            tx = cursor.x()
            ty = cursor.y() + self.sprite_h() * 0.55
            dx = tx - self.ax
            dy = ty - self.ay
            dist = math.hypot(dx, dy)
            if dist > FOLLOW_GAP:
                step = min(FOLLOW_SPEED * dt, dist - FOLLOW_GAP)
                self.ax += dx / dist * step
                self.ay += dy / dist * step
                if abs(dx) > 8:
                    self.facing = 1 if dx > 0 else -1
        elif self.can_wander():
            if self.walk_target is None:
                if now >= self.rest_until:
                    self._pick_target()
            else:
                dx = self.walk_target.x() - self.ax
                dy = self.walk_target.y() - self.ay
                dist = math.hypot(dx, dy)
                if dist < 4:
                    self.walk_target = None
                    self.rest_until = now + random.uniform(3.0, 9.0)
                else:
                    step = min(WALK_SPEED * dt, dist)
                    self.ax += dx / dist * step
                    self.ay += dy / dist * step
                    if abs(dx) > 6:
                        self.facing = 1 if dx > 0 else -1
        else:
            self.walk_target = None

        # 等确认的时候原地蹦两下叫你
        if self.base_state == "waiting":
            self.jump_cooldown -= dt
            if self.jump_cooldown <= 0:
                self.jump_cooldown = 1.1
                self._hop()

        self.ax = clamp(self.ax, rect.left() + half, rect.right() - half)
        self.ay = clamp(self.ay, rect.top() + self.sprite_h(), rect.bottom() - 2)

    def _hop(self):
        if self.hop_y == 0.0:
            self.hop_v = -300.0
            self.squash = 1.14

    def _pick_target(self):
        rect = self.screen_rect()
        half = self.sprite_w() / 2
        span_x = rect.width() * 0.4
        span_y = rect.height() * 0.22
        tx = clamp(self.ax + random.uniform(-span_x, span_x),
                   rect.left() + half, rect.right() - half)
        ty = clamp(self.ay + random.uniform(-span_y, span_y),
                   rect.top() + self.sprite_h(), rect.bottom() - 2)
        self.walk_target = QPoint(int(tx), int(ty))

    # ---------------- 姿态 ----------------

    def _settle_visuals(self, dt):
        moving = abs(self.vx) if self.flying else 0.0
        if not self.flying and self.walk_target is not None:
            moving = WALK_SPEED * (1 if self.facing > 0 else -1)
        elif self.flying:
            moving = self.vx

        target_lean = clamp(moving * 0.03, -10.0, 10.0)
        self.lean += (target_lean - self.lean) * min(1.0, dt * 7.0)

        self.squash += (1.0 - self.squash) * min(1.0, dt * 8.0)
        self.bob_phase += dt * (5.2 if self.walk_target is not None else 2.4)

        # 蹦一下
        if self.hop_v != 0.0 or self.hop_y < 0.0:
            self.hop_v += GRAVITY * dt
            self.hop_y += self.hop_v * dt
            if self.hop_y >= 0.0:
                self.hop_y = 0.0
                self.hop_v = 0.0
                self.squash = 0.88

    def bob_offset(self):
        if self.flying or self._dragging:
            return self.hop_y
        amp = 5.0 if self.walk_target is not None or self.follow_on else 3.0
        return math.sin(self.bob_phase) * amp + self.hop_y

    # ==================================================================
    # 几何
    # ==================================================================

    def sprite_w(self):
        return self._pw

    def sprite_h(self):
        return self._ph

    def _resize_to_frame(self):
        w = int(self._pw * 1.45)
        h = int(self._ph * 1.4)
        if self.size() != QSize(w, h):
            self.resize(w, h)

    def anchor_in_window(self):
        """脚下那个点在窗口里的位置。"""
        return self.width() / 2, self.height() - self.sprite_h() * 0.18

    def _sync_geometry(self):
        self._resize_to_frame()
        cx, by = self.anchor_in_window()
        self.move(int(self.ax - cx), int(self.ay + self.bob_offset() - by))

    def screen_rect(self):
        pt = QPoint(int(self.ax), int(self.ay))
        screen = QGuiApplication.screenAt(pt) or QGuiApplication.primaryScreen()
        return screen.availableGeometry()

    def _head_top(self):
        return self.y() + (self.height() - self.sprite_h() * 1.18)

    def _place_bubble(self):
        top = self._head_top()
        if self.hud.isVisible():
            top = self.hud.y() - 2
        self.bubble.anchor_to(self.x() + self.width() / 2, top)

    def _place_hud(self, now):
        self._sync_hud_hover(now)
        if not self.hud.isVisible():
            return
        self.hud.anchor_to(self.x() + self.width() / 2, self._head_top() + 6)
        # 血条要压在她上面，不然点不到；倒计时一秒刷一下就够了
        if now - self._hud_raise_at > 1.0:
            self._hud_raise_at = now
            self.hud.raise_()
            self.hud.update()

    def _sync_hud_hover(self,now,position=None):
        if not self.hud_on or not self.isVisible():
            self.hud.hide()
            self._hud_hover_until=0.
            return
        self.hud.anchor_to(self.x()+self.width()/2,self._head_top()+6)
        position=position if position is not None else QCursor.pos()
        on_pet=self.frameGeometry().contains(position)
        on_hud=False
        if self.hud.isVisible():
            # Keep the short gap between the character and clickable HUD usable.
            area=self.frameGeometry().united(self.hud.frameGeometry()).adjusted(-4,-4,4,4)
            on_hud=area.contains(position)
        if on_pet or on_hud:
            self._hud_hover_until=now+.32
            if not self.hud.isVisible():
                self.hud.show()
        elif now>=self._hud_hover_until:
            self.hud.hide()

    def _restore_position(self):
        saved = self.settings.value("anchor")
        rect = QGuiApplication.primaryScreen().availableGeometry()
        if saved is not None:
            try:
                self.ax = float(saved.x())
                self.ay = float(saved.y())
            except Exception:
                saved = None
        if saved is None:
            self.ax = rect.right() - 180
            self.ay = rect.bottom() - 40
        self._sync_geometry()

    def _save_position(self):
        self.settings.setValue("anchor", QPoint(int(self.ax), int(self.ay)))

    # ==================================================================
    # 画
    # ==================================================================

    def paintEvent(self, _event):
        pix = self._pix
        if pix.isNull():
            return
        p = QPainter(self)
        smooth = not self.pixel_sharp
        p.setRenderHint(QPainter.SmoothPixmapTransform, smooth)
        p.setRenderHint(QPainter.Antialiasing, smooth)

        cx, by = self.anchor_in_window()
        p.translate(cx, by)
        p.rotate(self.lean)
        # 压扁的时候横着胖一点，但别夸张
        sy = self.squash
        mirror = self.facing if self._flip else 1
        sx = mirror * (1.0 + (1.0 - sy) * 0.7)
        p.scale(sx, sy)
        p.drawPixmap(int(-pix.width() / 2), int(-pix.height()), pix)

    # ==================================================================
    # 鼠标
    # ==================================================================

    def mousePressEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self.open_panel()
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            self._press_screen = event.globalPosition().toPoint()
            self._press_anchor = (self.ax, self.ay)
            self._dragging = False
            self._drag_samples = [(time.time(), self.ax, self.ay)]
            self.walk_target = None
            self.flying = False
            self._last_touch_at = time.time()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._press_screen is None:
            return
        now_pt = event.globalPosition().toPoint()
        if not self._dragging:
            if (now_pt - self._press_screen).manhattanLength() < DRAG_THRESHOLD:
                return
            self._dragging = True
            self._overlay_until = time.time() + 999
            self._apply_state("held")
            self.say(STATES["held"]["bubble"], 1800)
        delta = now_pt - self._press_screen
        self.ax = self._press_anchor[0] + delta.x()
        self.ay = self._press_anchor[1] + delta.y()
        event.accept()

    def _update_drag(self):
        now = time.time()
        self._drag_samples.append((now, self.ax, self.ay))
        self._drag_samples = [s for s in self._drag_samples if now - s[0] < 0.12]

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        was_drag = self._dragging
        self._press_screen = None
        self._dragging = False
        self._overlay_until = 0.0
        self._last_touch_at = time.time()

        if not was_drag:
            self.play_once("patted")
        else:
            self._throw()
            self._save_position()
        event.accept()

    def _throw(self):
        samples = self._drag_samples
        if len(samples) >= 2 and self.physics_on:
            t0, x0, y0 = samples[0]
            t1, x1, y1 = samples[-1]
            dt = max(0.016, t1 - t0)
            self.vx = clamp((x1 - x0) / dt, -2600, 2600)
            self.vy = clamp((y1 - y0) / dt, -2600, 2600)
        else:
            self.vx = self.vy = 0.0

        if self.physics_on and (abs(self.vx) > 120 or abs(self.vy) > 120):
            self.flying = True
        else:
            self.flying = False
            self.vx = self.vy = 0.0
            self._apply_state(self.base_state)
            self.rest_until = time.time() + random.uniform(1.5, 3.0)
        self._drag_samples = []

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._last_touch_at = time.time()
            self.play_once("wave")
            self._hop()
            event.accept()

    def enterEvent(self, event):
        self._last_touch_at = time.time()
        if self.base_state == "sleeping":
            self.base_state = "idle"
            self._apply_state("idle")
        super().enterEvent(event)

    def contextMenuEvent(self, event):
        self.build_menu().exec(event.globalPos())

    def wheelEvent(self, event):
        """滚轮直接调大小。"""
        step = 1 if event.angleDelta().y() > 0 else -1
        idx = min(range(len(SCALE_CHOICES)),
                  key=lambda i: abs(SCALE_CHOICES[i] - self.scale))
        idx = clamp(idx + step, 0, len(SCALE_CHOICES) - 1)
        self.set_scale(SCALE_CHOICES[idx])
        event.accept()

    # ==================================================================
    # 菜单
    # ==================================================================

    def _info(self, menu, text):
        act = QAction(text, menu)
        act.setEnabled(False)
        menu.addAction(act)

    def _check(self, menu, label, attr, key):
        act = QAction(label, menu)
        act.setCheckable(True)
        act.setChecked(bool(getattr(self, attr)))
        act.toggled.connect(lambda checked, a=attr, k=key: self._toggle(a, k, checked))
        menu.addAction(act)
        return act

    def _radio(self, menu, choices, current, slot):
        group = QActionGroup(menu)
        group.setExclusive(True)
        for value, label in choices:
            act = QAction(label, menu)
            act.setCheckable(True)
            act.setChecked(value == current)
            act.triggered.connect(lambda _=False, v=value: slot(v))
            group.addAction(act)
            menu.addAction(act)

    def _sessions_line(self):
        n = len(self.tracker.sessions)
        if not n:
            return "现在没有 Claude / Codex 会话"
        busy = len(self.tracker.busy())
        waiting = len(self.tracker.waiting())
        parts = [f"{n} 个会话"]
        if busy:
            parts.append(f"{busy} 个在忙")
        if waiting:
            parts.append(f"{waiting} 个等你")
        return "，".join(parts)

    def set_theme_mode(self, name):
        self.theme = set_theme(name)
        self.settings.setValue("theme", self.theme)
        if hasattr(self.hud, "apply_theme"):
            self.hud.apply_theme(self.theme)
        else:
            self.hud.update()
        self.bubble.update()
        self.card.apply_theme(self.theme)
        if getattr(self, "strip", None) is not None:
            self.strip.refresh(force=True)
            if hasattr(self.strip, "_sync_win_glass"):
                self.strip._sync_win_glass()
        if getattr(self, "panel", None) is not None and hasattr(self.panel, "apply_theme"):
            self.panel.apply_theme(self.theme)

    def set_glass_opacity(self, pct):
        val = set_glass_opacity(pct)
        self.glass_opacity = val
        self.settings.setValue("glass_opacity", val)
        if hasattr(self.hud, "apply_theme"):
            self.hud.apply_theme(self.theme)
        else:
            self.hud.update()
        self.bubble.update()
        self.card.apply_theme(self.theme)
        if getattr(self, "strip", None) is not None:
            self.strip.refresh(force=True)
            if hasattr(self.strip, "_sync_win_glass"):
                self.strip._sync_win_glass()
        if getattr(self, "panel", None) is not None and hasattr(self.panel, "apply_theme"):
            self.panel.apply_theme(self.theme)
        return val

    def build_menu(self):
        menu = QMenu(self)
        from .common import is_glass_theme
        if is_glass_theme(self.theme):
            menu.setAttribute(Qt.WA_TranslucentBackground, True)
            if self.theme == "glass_dark":
                menu.setStyleSheet(
                    "QMenu { background: rgba(16, 22, 36, 188); color: rgb(246, 250, 255); "
                    "border: 1px solid rgba(255, 255, 255, 68); border-radius: 12px; padding: 4px; }"
                    "QMenu::item { padding: 5px 14px; border-radius: 7px; }"
                    "QMenu::item:selected { background: rgba(108, 190, 255, 62); }"
                    "QMenu::separator { height: 1px; background: rgba(255, 255, 255, 34); margin: 4px 8px; }"
                )
            else:
                menu.setStyleSheet(
                    "QMenu { background: rgba(246, 249, 255, 196); color: rgb(20, 28, 42); "
                    "border: 1px solid rgba(255, 255, 255, 215); border-radius: 12px; padding: 4px; }"
                    "QMenu::item { padding: 5px 14px; border-radius: 7px; }"
                    "QMenu::item:selected { background: rgba(10, 122, 255, 34); color: rgb(10, 114, 242); }"
                    "QMenu::separator { height: 1px; background: rgba(130, 152, 188, 60); margin: 4px 8px; }"
                )
        self._info(menu, f"当前：{STATES[self.state]['label']}{self.focus_left_text()}")
        self._info(menu, self.usage.brief())
        self._info(menu, self._sessions_line())
        self._info(menu, f"端口 {self.port}" if self.port else "端口未启动")
        menu.addSeparator()

        act = QAction("用量面板", menu)
        act.triggered.connect(lambda: self.open_panel(force_show=True))
        menu.addAction(act)
        act = QAction("统一统计看板", menu)
        act.triggered.connect(lambda: self.open_panel(force_show=True, tab="dashboard"))
        menu.addAction(act)
        act = QAction("今日摘要", menu)
        act.triggered.connect(self.show_stats)
        menu.addAction(act)
        from .common import THEME_LABELS, THEME_ORDER
        theme_menu = menu.addMenu(f"主题风格（{THEME_LABELS.get(get_theme(), get_theme())}）")
        t_grp = QActionGroup(theme_menu)
        t_grp.setExclusive(True)
        for tk in THEME_ORDER:
            ta = QAction(THEME_LABELS[tk], theme_menu)
            ta.setCheckable(True)
            ta.setChecked(get_theme() == tk)
            ta.triggered.connect(lambda _=False, k=tk: self.set_theme_mode(k))
            t_grp.addAction(ta)
            theme_menu.addAction(ta)
        theme_menu.addSeparator()
        next_t = QAction("快速切下一套主题", theme_menu)
        next_t.triggered.connect(self.cycle_theme_quick)
        theme_menu.addAction(next_t)

        pet_hide_act = QAction("仅隐藏桌宠（保留灵动岛）", menu)
        pet_hide_act.setCheckable(True)
        pet_hide_act.setChecked(bool(getattr(self, "_pet_only_hidden", False)))
        pet_hide_act.triggered.connect(lambda checked=False: self.set_pet_only_hidden(checked))
        menu.addAction(pet_hide_act)

        dnd_act = QAction("勿扰静音", menu)
        dnd_act.setCheckable(True)
        dnd_act.setChecked(bool(self.dnd))
        dnd_act.triggered.connect(lambda _=False: self.toggle_dnd_quick())
        menu.addAction(dnd_act)
        menu.addSeparator()

        act_menu = menu.addMenu("切换动作")
        group = QActionGroup(act_menu)
        group.setExclusive(True)
        for key in MENU_STATES:
            act = QAction(STATES[key]["label"], act_menu)
            act.setCheckable(True)
            act.setChecked(key == self.state)
            act.triggered.connect(lambda _=False, k=key: self._manual_state(k))
            group.addAction(act)
            act_menu.addAction(act)

        skin_menu = menu.addMenu("切换皮肤")
        sgroup = QActionGroup(skin_menu)
        sgroup.setExclusive(True)
        cur_skin = self.anim.active_skin_id()
        for sk in self.anim.available_skins():
            act = QAction(f"{sk['label']}（{sk['count']}）", skin_menu)
            act.setCheckable(True)
            act.setChecked(sk["id"] == cur_skin)
            act.triggered.connect(lambda _=False, sid=sk["id"]: self.set_skin(sid))
            sgroup.addAction(act)
            skin_menu.addAction(act)
        skin_menu.addSeparator()
        act = QAction("导入皮肤包 (.petpkg / .zip)…", skin_menu)
        act.triggered.connect(self.import_skin_package_interactive)
        skin_menu.addAction(act)
        act = QAction("导出当前皮肤包…", skin_menu)
        act.triggered.connect(lambda _=False: self.export_skin_package_interactive())
        skin_menu.addAction(act)
        act = QAction("导入 AI 精灵表为新皮肤…", skin_menu)
        act.triggered.connect(self.import_sprite_sheet)
        skin_menu.addAction(act)
        act = QAction("导入 GIF 文件夹为新皮肤…", skin_menu)
        act.triggered.connect(self.import_skin_folder)
        skin_menu.addAction(act)

        focus_menu = menu.addMenu("专注模式")
        fgroup = QActionGroup(focus_menu)
        fgroup.setExclusive(True)
        off = QAction("关闭", focus_menu)
        off.setCheckable(True)
        off.setChecked(not self.focus_on)
        off.triggered.connect(lambda _=False: self.stop_focus())
        fgroup.addAction(off)
        focus_menu.addAction(off)
        for m in FOCUS_CHOICES:
            act = QAction(f"{m} 分钟", focus_menu)
            act.setCheckable(True)
            act.setChecked(self.focus_on and self.focus_minutes == m)
            act.triggered.connect(lambda _=False, v=m: self.start_focus(v))
            fgroup.addAction(act)
            focus_menu.addAction(act)
        if self.focus_on:
            focus_menu.addSeparator()
            self._info(focus_menu, self.focus_left_text().strip("（）"))

        menu.addSeparator()
        act = QAction("设置…", menu)
        act.triggered.connect(self.open_settings)
        menu.addAction(act)
        upd_label = "正在更新…" if self._updater.is_busy() else f"检查更新（v{APP_VERSION}）"
        upd_act = QAction(upd_label, menu)
        upd_act.setEnabled(not self._updater.is_busy())
        upd_act.triggered.connect(self.check_updates)
        menu.addAction(upd_act)

        menu.addSeparator()
        act = QAction("重启桌宠", menu)
        act.triggered.connect(self.restart_app)
        menu.addAction(act)
        act = QAction("退出", menu)
        act.triggered.connect(self.quit_app)
        menu.addAction(act)
        return menu

    def add_extra_root(self):
        path = QFileDialog.getExistingDirectory(None, "选另一台电脑的 .claude\\projects 文件夹")
        if not path:
            return
        path = os.path.normpath(path)
        if os.path.normcase(path) == os.path.normcase(self.usage.scanner.root):
            self.say("这是这台电脑自己的记录，本来就在算了", 4000)
            return
        default = "另一台电脑"
        name, ok = QInputDialog.getText(None, "给这台电脑起个名字", "显示在用量统计里的名字：", text=default)
        if not ok:
            return
        roots = [r for r in self.usage.scanner.extra_roots if os.path.normcase(r[1]) != os.path.normcase(path)]
        roots.append((name.strip() or default, path))
        self.usage.set_extra_roots(roots)
        self.say(f"好，{name.strip() or default}的用量也一起算了", 4000)

    def remove_extra_root(self, path):
        roots = [r for r in self.usage.scanner.extra_roots if r[1] != path]
        self.usage.set_extra_roots(roots)
        self.say("以后不读这个文件夹了，已经算进去的历史记录还留着", 4500)

    def restart_app(self):
        """先起一只新的（它会等这只退干净），再退出。改了代码或者显示卡住的时候用。"""
        env = os.environ.copy()
        if getattr(sys, "frozen", False):
            cmd = [sys.executable]
        else:
            src_dir = os.path.join(APP_DIR, "src")
            if os.path.isdir(src_dir):
                prev = env.get("PYTHONPATH", "")
                env["PYTHONPATH"] = src_dir + (os.pathsep + prev if prev else "")
            cmd = [sys.executable, "-m", "petapp"]
        cmd += ["--after", str(os.getpid())]
        flags = 0x00000008 | 0x00000200 if sys.platform.startswith("win") else 0   # 脱离这只，独立运行
        try:
            subprocess.Popen(cmd, cwd=APP_DIR, env=env, creationflags=flags, close_fds=True)
        except Exception as err:
            self.say(f"重启失败：{err}", 5000)
            return
        self.quit_app()

    def _manual_state(self, key):
        self._overlay_until = 0.0
        self.base_state = key
        self.walk_target = None
        self._apply_state(key, force=True)
        text = STATES[key].get("bubble")
        if text:
            self.say(text, 4000)

    def _toggle(self, attr, key, checked):
        setattr(self, attr, checked)
        self.settings.setValue(key, checked)
        if key == "codex":
            self.codex.set_enabled(checked)
            if not checked:
                self.tracker.sessions = {sid:s for sid,s in self.tracker.sessions.items() if s.provider != 'codex'}
            self.on_codex_quota()
            self._refresh_views()
            if getattr(self, "strip", None) is not None:
                self.strip.refresh(force=True)
                self.strip.apply_visibility()
            if getattr(self, "panel", None) is not None and hasattr(self.panel, "bind_providers"):
                self.panel.bind_providers()
        if key == "on_top":
            self.apply_on_top()
        if key == "bubble" and not checked:
            self.bubble.dismiss()
        if key == "follow" and checked:
            self.walk_target = None
        if key == "hud":
            self._sync_hud_hover(time.time())
        if key == "fetch_quota":
            self.usage.set_fetch_enabled(checked)
        if key == "cli_fallback":
            self.usage.set_cli_fallback(checked)
        if key in ("approvals", "dnd"):
            self._sync_status()
            if not self.approvals_on or self.dnd:
                self._drop_cards()
        if key == "dnd" and checked:
            self.bubble.dismiss()
        if key == "privacy":
            self._refresh_views()

    def _sync_status(self):
        STATUS["approvals_on"] = bool(self.approvals_on and not self.dnd)
        STATUS["approval_timeout"] = int(self.approval_wait)

    def set_approval_wait(self, seconds):
        self.approval_wait = int(seconds)
        self.settings.setValue("approval_wait", self.approval_wait)
        self._sync_status()

    def set_idle_cleanup(self, minutes):
        self.idle_cleanup_min = int(minutes)
        self.settings.setValue("idle_cleanup", self.idle_cleanup_min)

    def autowake_enabled(self):
        return not os.path.exists(data_path("no-autowake"))

    def set_autowake(self, enabled):
        flag = data_path("no-autowake")
        try:
            if enabled and os.path.exists(flag):
                os.remove(flag)
            elif not enabled:
                with open(flag, "w", encoding="utf-8") as fh:
                    fh.write("有这个文件，新开 Claude Code 会话时就不会自动把桌宠叫起来。\n")
        except Exception as err:
            self.say(f"设置失败：{err}", 4000)

    def set_scale(self, value):
        self.scale = float(value)
        self.settings.setValue("scale", self.scale)
        self.anim.set_scale(self.scale)
        self._resize_to_frame()

    def set_pixel_sharp(self, enabled):
        self.pixel_sharp = bool(enabled)
        self.settings.setValue("pixel_sharp", self.pixel_sharp)
        self.anim.set_pixel_sharp(self.pixel_sharp)
        self._refresh_frame()
        self._paint_sig = None
        self.update()
        self._refresh_tray_icon()

    def open_assets_dir(self):
        os.makedirs(ASSET_DIR, exist_ok=True)
        try:
            if sys.platform.startswith("win") and hasattr(os, "startfile"):
                os.startfile(ASSET_DIR)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(ASSET_DIR))
        except Exception as err:
            self.say(f"打不开素材目录：{err}", 4000)

    def set_skin(self, skin_id, quiet=False):
        self.skin = str(skin_id or "default")
        self.settings.setValue("skin", self.skin)
        self.anim.set_skin(self.skin, sorted({s["gif"] for s in STATES.values()}))
        self.anim.play(STATES[self.state]["gif"])
        self._refresh_frame()
        self._sync_geometry()
        self._paint_sig = None
        self.update()
        self._refresh_tray_icon()
        if not quiet:
            label = next((s["label"] for s in self.anim.available_skins() if s["id"] == self.anim.active_skin_id()), self.skin)
            self.say(f"已切换皮肤：{label}", 3000)

    def reload_assets(self, quiet=False):
        self.anim.reload(sorted({s["gif"] for s in STATES.values()}))
        self.anim.play(STATES[self.state]["gif"])
        self._refresh_frame()
        self._sync_geometry()
        self._paint_sig = None
        self.update()
        self._refresh_tray_icon()
        if not quiet:
            label = next((s["label"] for s in self.anim.available_skins() if s["id"] == self.anim.active_skin_id()), "默认")
            self.say(f"素材已重载（当前：{label}）", 3000)

    def import_sprite_sheet(self):
        from .animator import SKINS_SUBDIR, sanitize_skin_name
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 AI 生成的像素精灵表（3×3 九宫格或 1×4 走路条）",
            ASSET_DIR,
            "图片文件 (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if not path:
            return
        cur = self.anim.active_skin_id()
        default_name = cur[len(SKINS_SUBDIR) + 1:] if cur.startswith(f"{SKINS_SUBDIR}/") else os.path.splitext(os.path.basename(path))[0]
        raw_name, ok = QInputDialog.getText(
            self, "保存为皮肤",
            "输入皮肤名字（填已有皮肤名可追加/覆盖走路动作）：",
            text=default_name or "我的像素皮肤",
        )
        if not ok:
            return
        name = sanitize_skin_name(raw_name)
        if not name:
            self.say("皮肤名不能为空", 3000)
            return
        target_dir = os.path.join(ASSET_DIR, SKINS_SUBDIR, name)
        skin_id = f"{SKINS_SUBDIR}/{name}"
        try:
            from . import sprite_slicer
            self.anim.release()
            written = sprite_slicer.slice_sheet_to_assets(path, target_dir, layout="auto")
            self.set_skin(skin_id, quiet=True)
            self.play_once("cheer", f"皮肤「{name}」已保存并启用（{len(written)} 个动作）", hold_ms=3500)
        except Exception as err:
            self.reload_assets(quiet=True)
            self.say(f"导入失败：{err}", 5000)

    def import_skin_folder(self):
        import shutil
        from .animator import ASSET_EXTS, SKINS_SUBDIR, sanitize_skin_name
        src_dir = QFileDialog.getExistingDirectory(self, "选择装有角色 GIF 的文件夹", ASSET_DIR)
        if not src_dir:
            return
        files = sorted(
            f for f in os.listdir(src_dir)
            if os.path.isfile(os.path.join(src_dir, f)) and f.lower().endswith(ASSET_EXTS)
        )
        if not files:
            self.say("这个文件夹里没有找到 GIF / PNG / WebP 素材", 4000)
            return
        raw_name, ok = QInputDialog.getText(
            self, "保存为新皮肤",
            f"找到 {len(files)} 个素材文件，给这套皮肤起个名字：",
            text=os.path.basename(os.path.normpath(src_dir)) or "我的皮肤",
        )
        if not ok:
            return
        name = sanitize_skin_name(raw_name)
        if not name:
            self.say("皮肤名不能为空", 3000)
            return
        target_dir = os.path.join(ASSET_DIR, SKINS_SUBDIR, name)
        skin_id = f"{SKINS_SUBDIR}/{name}"
        try:
            self.anim.release()
            os.makedirs(target_dir, exist_ok=True)
            for fname in files:
                src_f = os.path.join(src_dir, fname)
                dst_f = os.path.join(target_dir, fname)
                if os.path.normcase(os.path.abspath(src_f)) != os.path.normcase(os.path.abspath(dst_f)):
                    shutil.copy2(src_f, dst_f)
            self.set_skin(skin_id, quiet=True)
            self.play_once("cheer", f"已保存并切换皮肤「{name}」（{len(files)} 个素材）", hold_ms=3500)
        except Exception as err:
            self.reload_assets(quiet=True)
            self.say(f"导入失败：{err}", 5000)

    def delete_skin(self, skin_id=None):
        import shutil
        from PySide6.QtWidgets import QMessageBox
        from .animator import SKINS_SUBDIR, sanitize_skin_name
        sid = str(skin_id or self.anim.active_skin_id())
        if not sid.startswith(f"{SKINS_SUBDIR}/"):
            self.say("内置皮肤 Hanaki 不可删除", 3000)
            return
        name = sanitize_skin_name(sid[len(SKINS_SUBDIR) + 1:])
        target_dir = os.path.join(ASSET_DIR, SKINS_SUBDIR, name)
        if not name or not os.path.isdir(target_dir):
            return
        ans = QMessageBox.question(
            None, "删除皮肤",
            f"确定要删除已保存的皮肤「{name}」吗？（不会影响内置皮肤 Hanaki）",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        try:
            self.anim.release()
            shutil.rmtree(target_dir)
            self.set_skin("default", quiet=True)
            self.say(f"已删除皮肤「{name}」，切回 Hanaki", 3500)
        except Exception as err:
            self.reload_assets(quiet=True)
            self.say(f"删除失败：{err}", 5000)

    def replace_skin_slot(self, slot_filename, src_path):
        """把某张图片直接写入当前皮肤的指定动作槽位；若当前为内置皮肤则自动另存一份自定义皮肤。"""
        from .animator import (PRESET_PREFIX, SKIN_DEFAULT, SKIN_ROOT, SKINS_SUBDIR, clone_skin,
                               replace_skin_slot as _replace_slot, unique_skin_name)
        cur = self.anim.active_skin_id()
        target_skin = cur
        if cur == SKIN_DEFAULT or str(cur).startswith(PRESET_PREFIX):
            new_name = unique_skin_name(ASSET_DIR, "我的皮肤")
            target_skin = clone_skin(ASSET_DIR, self.anim.active_skin_dir(), new_name)
            target_dir = os.path.join(ASSET_DIR, SKINS_SUBDIR, new_name)
        elif cur == SKIN_ROOT:
            target_dir = ASSET_DIR
        else:
            target_dir = self.anim.active_skin_dir()
        self.anim.release()
        _replace_slot(target_dir, slot_filename, src_path)
        self.set_skin(target_skin, quiet=True)
        return target_skin

    def replace_skin_slot_interactive(self, slot_filename, label=""):
        title = f"替换「{label or slot_filename}」动作图片"
        path, _ = QFileDialog.getOpenFileName(
            self,
            title,
            ASSET_DIR,
            "图片 / 动图 (*.gif *.png *.webp *.jpg *.jpeg *.bmp)",
        )
        if not path:
            return
        try:
            cur = self.anim.active_skin_id()
            was_builtin = (cur == "default" or str(cur).startswith("preset/"))
            new_sid = self.replace_skin_slot(slot_filename, path)
            extra = f"（已自动另存为「{new_sid.split('/', 1)[-1]}」）" if was_builtin else ""
            self.play_once("cheer", f"已替换「{label or slot_filename}」{extra}", hold_ms=3000)
        except Exception as err:
            self.reload_assets(quiet=True)
            self.say(f"替换失败：{err}", 5000)

    def rename_current_skin(self, skin_id=None):
        from .animator import (PRESET_PREFIX, SKIN_DEFAULT, SKINS_SUBDIR, clone_skin,
                               rename_skin as _rename_skin, sanitize_skin_name)
        sid = str(skin_id or self.anim.active_skin_id())
        if sid.startswith(f"{SKINS_SUBDIR}/"):
            old = sid[len(SKINS_SUBDIR) + 1:]
            raw, ok = QInputDialog.getText(self, "重命名皮肤", "输入新的皮肤名字：", text=old)
            if not ok:
                return
            name = sanitize_skin_name(raw)
            if not name:
                self.say("皮肤名不能为空", 3000)
                return
            try:
                self.anim.release()
                new_sid = _rename_skin(ASSET_DIR, sid, name)
                self.set_skin(new_sid, quiet=True)
                self.say(f"皮肤已改名为「{name}」", 3000)
            except Exception as err:
                self.reload_assets(quiet=True)
                self.say(f"改名失败：{err}", 5000)
        else:
            # 内置皮肤或根目录素材：直接另存为自定义皮肤，方便改名和自由换图
            default_name = "我的皮肤" if (sid == SKIN_DEFAULT or sid.startswith(PRESET_PREFIX)) else "旧版素材"
            raw, ok = QInputDialog.getText(self, "另存为自定义皮肤", "输入皮肤名字：", text=default_name)
            if not ok:
                return
            name = sanitize_skin_name(raw)
            if not name:
                self.say("皮肤名不能为空", 3000)
                return
            try:
                self.anim.release()
                new_sid = clone_skin(ASSET_DIR, self.anim.active_skin_dir(), name)
                self.set_skin(new_sid, quiet=True)
                self.say(f"已保存为皮肤「{name}」", 3000)
            except Exception as err:
                self.reload_assets(quiet=True)
                self.say(f"保存失败：{err}", 5000)

    def export_skin_package_interactive(self, skin_id=None):
        from PySide6.QtWidgets import QMessageBox
        from .animator import export_skin_package, sanitize_skin_name
        sid = skin_id or self.anim.active_skin_id()
        label = next((s["label"] for s in self.anim.available_skins() if s["id"] == sid), "Hanaki")
        safe = sanitize_skin_name(label) or "Hanaki"
        default_name = f"claude-pet-skin-{safe}.petpkg"
        path, _ = QFileDialog.getSaveFileName(
            self.panel or self,
            "导出可分享皮肤包",
            default_name,
            "Claude Pet 皮肤包 (*.petpkg);;ZIP 压缩包 (*.zip)",
        )
        if not path:
            return False
        if not path.lower().endswith((".petpkg", ".zip")):
            path += ".petpkg"
        try:
            manifest = export_skin_package(sid, path, ASSET_DIR, DEFAULT_ASSET_DIR)
        except Exception as exc:
            QMessageBox.warning(self.panel or self, "导出失败", f"导出皮肤包失败：{exc}")
            return False
        self.say(f"已导出皮肤包「{manifest.get('name', label)}」（{len(manifest.get('files') or [])} 个动作）", 4500)
        return True

    def import_skin_package_interactive(self):
        from PySide6.QtWidgets import QMessageBox
        from .animator import import_skin_package
        path, _ = QFileDialog.getOpenFileName(
            self.panel or self,
            "选择要导入的皮肤包",
            "",
            "皮肤包 (*.petpkg *.zip)",
        )
        if not path:
            return False
        try:
            self.anim.release()
            res = import_skin_package(path, ASSET_DIR)
            self.set_skin(res["skin_id"], quiet=True)
        except Exception as exc:
            self.reload_assets(quiet=True)
            QMessageBox.warning(self.panel or self, "导入失败", f"导入皮肤包失败：{exc}")
            return False
        self.play_once("cheer", f"已导入皮肤「{res['name']}」（{res['files']} 个动作）", hold_ms=3600)
        return True

    def import_dropped_path(self, path):
        """拖拽文件夹 / 皮肤包(.petpkg/.zip) / 精灵表 / 单张 GIF 或图片到桌宠或设置页，自动识别并换皮。"""
        import shutil
        from . import sprite_slicer
        from .animator import (ASSET_EXTS, PRESET_PREFIX, SKIN_DEFAULT, SKIN_PKG_EXTS, SKIN_SLOTS,
                               SKINS_SUBDIR, clone_skin, import_skin_package, unique_skin_name)

        p = str(path or "").strip()
        if not p or not os.path.exists(p):
            return False, "找不到拖入的文件"

        # 0. 拖入 .petpkg / .zip 皮肤包 -> 一键安全校验并切换皮肤
        if os.path.isfile(p) and p.lower().endswith(SKIN_PKG_EXTS):
            try:
                self.anim.release()
                res = import_skin_package(p, ASSET_DIR)
                self.set_skin(res["skin_id"], quiet=True)
                msg = f"已导入皮肤包「{res['name']}」（{res['files']} 个素材）"
                self.play_once("cheer", msg, hold_ms=3600)
                return True, msg
            except Exception as err:
                self.reload_assets(quiet=True)
                msg = f"导入皮肤包失败：{err}"
                self.say(msg, 5000)
                return False, msg

        # 1. 拖入文件夹 -> 导入为新自定义皮肤
        if os.path.isdir(p):
            files = sorted(
                f for f in os.listdir(p)
                if os.path.isfile(os.path.join(p, f)) and f.lower().endswith(ASSET_EXTS)
            )
            if not files:
                msg = "这个文件夹里没有 GIF / PNG / WebP 素材"
                self.say(msg, 4500)
                return False, msg
            name = unique_skin_name(ASSET_DIR, os.path.basename(p.rstrip("\\/")) or "新皮肤")
            target_dir = os.path.join(ASSET_DIR, SKINS_SUBDIR, name)
            try:
                self.anim.release()
                os.makedirs(target_dir, exist_ok=True)
                for fname in files:
                    src_f = os.path.join(p, fname)
                    dst_f = os.path.join(target_dir, fname)
                    if os.path.normcase(os.path.abspath(src_f)) != os.path.normcase(os.path.abspath(dst_f)):
                        shutil.copy2(src_f, dst_f)
                self.set_skin(f"{SKINS_SUBDIR}/{name}", quiet=True)
                msg = f"已拖入并切换皮肤「{name}」（{len(files)} 个素材）"
                self.play_once("cheer", msg, hold_ms=3500)
                return True, msg
            except Exception as err:
                self.reload_assets(quiet=True)
                msg = f"导入皮肤文件夹失败：{err}"
                self.say(msg, 5000)
                return False, msg

        low = p.lower()
        if not low.endswith((".gif", ".png", ".webp", ".jpg", ".jpeg", ".bmp")):
            msg = "仅支持拖入 .petpkg / .zip 皮肤包、精灵表图片、GIF 动图或皮肤文件夹"
            self.say(msg, 4000)
            return False, msg

        # 2. 拖入单张 GIF -> 匹配同名槽位或写入待机图
        if low.endswith(".gif"):
            valid_slots = {s[0] for s in SKIN_SLOTS}
            base = os.path.basename(p)
            slot = base if base in valid_slots else "06_idle.gif"
            try:
                self.replace_skin_slot(slot, p)
                msg = f"已拖入替换「{slot}」"
                self.play_once("cheer", msg, hold_ms=3200)
                return True, msg
            except Exception as err:
                self.reload_assets(quiet=True)
                msg = f"替换失败：{err}"
                self.say(msg, 5000)
                return False, msg

        # 3. 拖入静态图 -> 自动判断 1x4 走路条 / 3x3 精灵表 / 单张待机图
        try:
            img = sprite_slicer.load_rgba(p)
            if img.width / max(1, img.height) >= 2.0:
                cur = self.anim.active_skin_id()
                target_skin = cur
                if cur == SKIN_DEFAULT or str(cur).startswith(PRESET_PREFIX):
                    name = unique_skin_name(ASSET_DIR, "我的皮肤")
                    target_skin = clone_skin(ASSET_DIR, self.anim.active_skin_dir(), name)
                    target_dir = os.path.join(ASSET_DIR, SKINS_SUBDIR, name)
                else:
                    target_dir = self.anim.active_skin_dir()
                self.anim.release()
                sprite_slicer.slice_sheet_to_assets(p, target_dir, layout="walk")
                self.set_skin(target_skin, quiet=True)
                msg = "已自动切好走路动画并换上！"
                self.play_once("cheer", msg, hold_ms=3500)
                return True, msg
            if max(img.width, img.height) >= 260:
                stem = os.path.splitext(os.path.basename(p))[0] or "新皮肤"
                name = unique_skin_name(ASSET_DIR, stem)
                target_dir = os.path.join(ASSET_DIR, SKINS_SUBDIR, name)
                self.anim.release()
                written = sprite_slicer.slice_sheet_to_assets(p, target_dir, layout="3x3")
                self.set_skin(f"{SKINS_SUBDIR}/{name}", quiet=True)
                msg = f"已自动切图并切换皮肤「{name}」（{len(written)} 个动作）"
                self.play_once("cheer", msg, hold_ms=3500)
                return True, msg
            self.replace_skin_slot("06_idle.gif", p)
            msg = "已替换待机图！"
            self.play_once("cheer", msg, hold_ms=3200)
            return True, msg
        except Exception as err:
            self.reload_assets(quiet=True)
            msg = f"拖入图片处理失败：{err}"
            self.say(msg, 5000)
            return False, msg

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    self.import_dropped_path(url.toLocalFile())
                    event.acceptProposedAction()
                    return
        super().dropEvent(event)

    def _on_strip_order_changed(self):
        if self.panel is not None:
            if hasattr(self.panel, "overview_page"):
                self.panel.overview_page._sig = None
            if hasattr(self.panel, "settings_page"):
                self.panel.settings_page._strip_order_sig = None
            if self.panel.isVisible():
                self.panel.refresh()

    def restore_default_assets(self):
        self.set_skin("default")

    def open_settings(self):
        self.open_panel(force_show=True, tab="settings")

    def open_data_dir(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        try:
            if sys.platform.startswith("win") and hasattr(os, "startfile"):
                os.startfile(DATA_DIR)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(DATA_DIR))
        except Exception as err:
            self.say(f"打不开数据目录：{err}", 4000)

    # ==================================================================
    # 首次引导、应用内连接 Claude Code 与一键体检
    # ==================================================================

    def _maybe_show_welcome(self):
        if self.settings.value("onboarded_v1", False, type=bool):
            return
        if os.environ.get("CLAUDE_PET_NO_ONBOARDING") == "1":
            return
        if QGuiApplication.platformName() == "offscreen":
            return
        self.show_welcome_dialog()

    def show_welcome_dialog(self):
        from .onboarding import WelcomeDialog, detect_local_ai
        dlg = WelcomeDialog(self, detect_local_ai(), parent=None)
        dlg.exec()
        if self.panel is not None:
            self.panel.refresh()

    def connect_claude_hooks(self, quiet=False):
        from . import install_hooks
        ok, msg = install_hooks.install_hooks_api(
            port=self.port,
            approve=self.approvals_on,
            statusline=True,
        )
        if not quiet:
            self.say(msg, 5500)
        if self.panel is not None:
            self.panel.refresh()
        return ok, msg

    def disconnect_claude_hooks(self, quiet=False):
        from . import install_hooks
        ok, msg = install_hooks.remove_hooks_api()
        if not quiet:
            self.say(msg, 4500)
        if self.panel is not None:
            self.panel.refresh()
        return ok, msg

    @staticmethod
    def redact_diagnostic_text(text):
        """对诊断信息中的 API Key、Bearer Token 与同步密钥做安全脱敏。"""
        import re
        s = str(text or "")
        patterns = (
            (r"(?i)(Bearer\s+)[A-Za-z0-9._\-]{8,}", r"\1[REDACTED]"),
            (r"\b(sk|sk-ant|sk-proj|ghp|gho|AIza|ya29)[A-Za-z0-9._\-]{6,}\b", r"\1-[REDACTED]"),
            (r"(?i)((?:api[_-]?key|token|secret|authorization)\s*[:=]\s*[\"']?)[^\s\"',;}]{6,}", r"\1[REDACTED]"),
        )
        for pat, rep in patterns:
            s = re.sub(pat, rep, s)
        return s

    def build_diagnostic_report(self):
        """生成可安全发给 GitHub Issue 的脱敏诊断文本。"""
        import platform
        import shutil
        from . import agent_stats, install_hooks

        st = install_hooks.hooks_status()
        gem_st = agent_stats.gemini_hooks_status()
        cur_st = agent_stats.cursor_hooks_status()
        mode = "portable" if getattr(sys, "frozen", False) else "source"
        la = getattr(self, "local_agents", None) or {}
        la_found = [k for k, v in la.items() if isinstance(v, dict) and v.get("found")]
        lines = [
            f"Claude Pet v{APP_VERSION} ({mode})",
            f"OS: {platform.platform()} | Python: {sys.version.split()[0]}",
            f"Skin: {self.anim.active_skin_id()} | Port: {self.port} | curl: {bool(shutil.which('curl'))}",
            f"Theme: {get_theme()} (glass_opacity={getattr(self, 'glass_opacity', 52)}%) | Dialogue: {getattr(self, 'dialogue_pack', 'default')}",
            f"Quiet hours: enabled={getattr(self, 'quiet_hours_on', False)} ({getattr(self, 'quiet_start_hour', 23):02d}:00-{getattr(self, 'quiet_end_hour', 8):02d}:00)",
            f"Claude hooks: installed={st.get('installed')} count={st.get('count')} path_matches={st.get('path_matches')}",
            f"Gemini CLI hooks: installed={gem_st.get('installed')} | Cursor hooks: installed={cur_st.get('installed')}",
            f"Codex enabled: {self.codex_on} | Local agents detected: {', '.join(la_found) or 'none'}",
        ]
        prov_lines = []
        for pid, p in getattr(self, "providers", {}).items():
            pst = p.state()
            prov_lines.append(f"  - {pid} ({p.kind}): windows={len(pst.get('windows') or [])} err={pst.get('error') or 'none'}")
        if prov_lines:
            lines.append("Providers:")
            lines.extend(prov_lines)

        log_path = data_path("pet.log")
        if os.path.isfile(log_path):
            try:
                with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
                    tail = fh.readlines()[-20:]
                if tail:
                    lines.append("Recent pet.log (last 20 lines):")
                    lines.extend(line.rstrip() for line in tail)
            except Exception:
                pass
        return self.redact_diagnostic_text("\n".join(lines))

    def copy_diagnostic_report(self):
        """一键复制脱敏诊断报告到剪贴板，方便反馈排障。"""
        report = self.build_diagnostic_report()
        QApplication.clipboard().setText(report)
        self.say("已复制脱敏诊断报告（已自动隐藏全部密钥）", 4500)
        return report

    def run_self_check_gui(self):
        import shutil
        from PySide6.QtWidgets import QMessageBox
        from . import install_hooks
        from .onboarding import detect_local_ai

        det = detect_local_ai()
        st = install_hooks.hooks_status()
        lines = []
        mode = "便携版（内置运行环境）" if getattr(sys, "frozen", False) else f"源码版（Python {sys.version_info.major}.{sys.version_info.minor}）"
        lines.append(f"✅ 运行环境：{mode}")
        lines.append(f"✅ 当前皮肤：{self.anim.active_skin_id()}（已加载）")
        lines.append(f"✅ 本地事件端口：127.0.0.1:{self.port}")
        if shutil.which("curl"):
            lines.append("✅ curl：已就绪")
        else:
            lines.append("⚠️ curl：未找到（Claude Code 通知依赖系统 curl）")

        if st.get("installed") and st.get("path_matches", True):
            lines.append(f"✅ Claude Code：已连接（{st.get('count', 0)} 条通知）")
        elif st.get("installed"):
            lines.append("⚠️ Claude Code：已连接但文件夹位置变动，点「重新连接」即可修复")
        elif det.get("claude_installed"):
            lines.append("⚠️ Claude Code：已安装但未连接，在设置页点「⚡ 一键连接」即可")
        else:
            lines.append("ℹ️ Claude Code：未检测到本机目录（如只看桌面宠物/其他 AI 可忽略）")

        lines.append(f"{'✅' if self.codex_on else 'ℹ️'} Codex 监控：{'已开启' if self.codex_on else '未开启'}")
        extra_names = [p.name for p in getattr(self, "providers", {}).values() if p.kind not in ("claude", "codex")]
        if extra_names:
            lines.append("✅ 已启用的外部来源：" + "、".join(extra_names))

        box = QMessageBox(None)
        box.setWindowTitle("Claude Pet 一键体检")
        box.setText("\n".join(lines))
        btn_fix = None
        if det.get("claude_installed") and (not st.get("installed") or not st.get("path_matches", True)):
            btn_fix = box.addButton("⚡ 立即连接 Claude Code", QMessageBox.ActionRole)
        btn_copy = box.addButton("📋 复制诊断信息", QMessageBox.ActionRole)
        box.addButton("知道了", QMessageBox.AcceptRole)
        box.exec()
        clicked = box.clickedButton()
        if btn_fix is not None and clicked == btn_fix:
            self.connect_claude_hooks()
        elif clicked == btn_copy:
            QApplication.clipboard().setText(self.build_diagnostic_report())
            self.say("已复制脱敏诊断信息（已自动隐藏密钥）", 4500)

    # ==================================================================
    # 快速更新
    # ==================================================================

    def _set_update_ui(self, text, busy=False):
        self._update_status_text = text
        if self.panel is not None and hasattr(self.panel, "settings_page"):
            self.panel.settings_page.set_update_status(text, busy=busy)

    def _sync_update_badge(self):
        avail = self._available_update
        has_upd = bool(avail and avail.get("has_update"))
        tag = (avail.get("tag") or f"v{avail.get('latest', '')}") if has_upd else ""
        if self.panel is not None and hasattr(self.panel, "set_update_badge"):
            self.panel.set_update_badge(has_upd, tag)
            if hasattr(self.panel, "settings_page"):
                self.panel.settings_page.refresh()

    def _maybe_auto_check_update(self, now=None):
        """每天最多静默检查一次 GitHub 新版本；无更新或离线时完全不打扰用户。"""
        if QGuiApplication.platformName() == "offscreen":
            return False
        ts = time.time() if now is None else float(now)
        try:
            last = float(self.settings.value("last_auto_update_check", 0) or 0)
        except (TypeError, ValueError):
            last = 0.0
        if ts - last < 86400:
            return False
        self.settings.setValue("last_auto_update_check", ts)
        if not self._updater.is_busy():
            self._updater.check_async(silent=True)
            return True
        return False

    def check_updates(self):
        if self._updater.is_busy():
            return
        if self._available_update and self._available_update.get("has_update"):
            # 便携版若上次缓存时 ZIP 还没传完（zip_url 为空），强制重新拉取 GitHub，不复用旧缓存
            if not (getattr(sys, "frozen", False) and not self._available_update.get("zip_url")):
                info = dict(self._available_update)
                info["silent"] = False
                self._prompt_update(info)
                return
            self._available_update = None
        self._set_update_ui("正在检查 GitHub 最新版本…", busy=True)
        self.say("正在检查更新…", 3000)
        self._updater.check_async(silent=False)

    def _on_update_checked(self, info):
        silent = bool(info.get("silent"))
        if not info.get("has_update"):
            self._available_update = None
            self._sync_update_badge()
            if not silent:
                msg = f"已是最新版本（v{info.get('current', APP_VERSION)}）"
                self._set_update_ui(msg, busy=False)
                self.say(msg, 4000)
            return

        self._available_update = dict(info)
        tag = info.get("tag") or f"v{info.get('latest', '')}"
        pre = "（预览版）" if info.get("prerelease") else ""
        self._set_update_ui(f"发现新版本 {tag}{pre} · 点上方按钮一键更新", busy=False)
        self._sync_update_badge()

        if silent:
            prev_tag = str(self.settings.value("notified_update_tag", "") or "")
            if prev_tag != tag:
                self.settings.setValue("notified_update_tag", tag)
                if not self.dnd:
                    self.say(f"发现新版本 {tag}，点 ⚙ 设置即可一键更新～", 7000)
            return

        self._prompt_update(info)

    def _prompt_update(self, info):
        from PySide6.QtWidgets import QMessageBox
        tag = info.get("tag") or f"v{info.get('latest', '')}"
        pre = "（预览版）" if info.get("prerelease") else ""
        notes = (info.get("body") or "").strip()
        if len(notes) > 420:
            notes = notes[:420].rstrip() + "…"
        mode = "便携版自动下载替换并重启" if getattr(sys, "frozen", False) else "源码版 git pull 并重启"
        self._set_update_ui(f"发现新版本 {tag}{pre}，等待确认更新", busy=False)

        box = QMessageBox(None)
        box.setWindowTitle("发现新版本")
        box.setText(f"当前版本：v{APP_VERSION}\n最新版本：{tag}{pre}\n更新方式：{mode}（自动保留 data 与自定义素材）")
        if notes:
            box.setInformativeText(notes)
        btn_now = box.addButton("立即更新", QMessageBox.AcceptRole)
        btn_web = box.addButton("打开发布页", QMessageBox.ActionRole)
        box.addButton("稍后再说", QMessageBox.RejectRole)
        box.exec()

        clicked = box.clickedButton()
        if clicked == btn_web:
            QDesktopServices.openUrl(QUrl(info.get("html_url") or ""))
            return
        if clicked != btn_now:
            self._set_update_ui(f"已发现 {tag}（点上方按钮随时更新）", busy=False)
            return

        self._set_update_ui(f"正在更新到 {tag}…", busy=True)
        self.say(f"开始更新到 {tag}，完成后会自动重启…", 6000)
        self._updater.apply_async(info)

    def _on_update_progress(self, _pct, text):
        self._set_update_ui(text, busy=True)

    def _on_update_ready_portable(self, script_path):
        self._set_update_ui("更新包就绪，正在重启应用更新…", busy=True)
        try:
            self.anim.release()
            updater.launch_windows_update(script_path, APP_DIR)
        except Exception as err:
            self._set_update_ui(f"启动更新脚本失败：{err}", busy=False)
            self.say(f"启动更新失败：{err}", 6000)
            return
        self.quit_app()

    def _on_update_ready_source(self, msg):
        self._set_update_ui("源码已更新，正在重启…", busy=False)
        self.say("代码拉取完成，正在重启桌宠…", 3000)
        self.restart_app()

    def _on_update_failed(self, err):
        self._available_update = None
        self._sync_update_badge()
        self._set_update_ui(err, busy=False)
        self.say(err, 6000)

    def apply_on_top(self):
        self.setWindowFlag(Qt.WindowStaysOnTopHint, self.on_top)
        self.show()
        self.hud.setWindowFlag(Qt.WindowStaysOnTopHint, self.on_top)
        self._sync_hud_hover(time.time())

    def reset_position(self):
        rect = QGuiApplication.primaryScreen().availableGeometry()
        self.flying = False
        self.walk_target = None
        self.vx = self.vy = 0.0
        self.ax = rect.right() - 180
        self.ay = rect.bottom() - 40
        self._save_position()

    def show_stats(self):
        lines = []
        for key, label in STAT_LABELS:
            lines.append(f"{label} {self.stats.get(key, 0)}")
        text = "今天：" + "，".join(lines)

        extra = []
        work = int(self.stats.get("work_s", 0) or 0)
        if work:
            extra.append(f"Claude 干了 {fmt_span(work)}")
        sat = self.ambient.sitting_minutes()
        if sat >= 5:
            extra.append(f"你已经连着坐了 {sat} 分钟")
        if self.ambient.cpu_percent is not None:
            extra.append(f"CPU {self.ambient.cpu_percent:.0f}%")
        if self.focus_on:
            extra.append(self.focus_left_text().strip("（）"))
        if extra:
            text += "。" + "，".join(extra)
        today = (self.usage.local or {}).get("r1") or {}
        sub = []
        if today.get("tokens"):
            sub.append(f"今天 {fmt_tokens(today['tokens'])} tokens，按 API 价约 {fmt_money(today.get('cost', 0))}")
        sub.append(self.usage.brief())
        self.say(text, 10000, sub="；".join(sub))

    # ==================================================================
    # 统计
    # ==================================================================

    def _today(self):
        return time.strftime("%Y-%m-%d")

    def _load_stats(self):
        day = self.settings.value("stats_day", "")
        if day != self._today():
            return {}
        data = {}
        for key in STAT_KEYS:
            data[key] = int(self.settings.value(f"stats/{key}", 0))
        return data

    def _save_stats(self):
        self.settings.setValue("stats_day", self._today())
        for key in STAT_KEYS:
            self.settings.setValue(f"stats/{key}", int(self.stats.get(key, 0)))

    # ==================================================================
    # 开机自启
    # ==================================================================

    def _startup_path(self):
        if sys.platform != "win32":
            return None
        appdata = os.environ.get("APPDATA")
        if not appdata:
            return None
        folder = os.path.join(
            appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup"
        )
        return os.path.join(folder, "claude-pet.vbs")

    def autostart_enabled(self):
        path = self._startup_path()
        return bool(path) and os.path.exists(path)

    def set_autostart(self, enabled):
        path = self._startup_path()
        if not path:
            self.say("这个功能只在 Windows 上有", 3000)
            return
        try:
            if enabled:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                extra_env = ""
                if getattr(sys, "frozen", False):
                    cmd = f'"""{sys.executable}"""'
                else:
                    pyw = sys.executable.replace("python.exe", "pythonw.exe")
                    src_dir = os.path.join(APP_DIR, "src")
                    extra_env = f'sh.Environment("PROCESS")("PYTHONPATH") = "{src_dir}"\r\n'
                    cmd = f'"""{pyw}"" -m petapp"'
                script = (
                    'Set sh = CreateObject("WScript.Shell")\r\n'
                    f'sh.CurrentDirectory = "{APP_DIR}"\r\n'
                    f"{extra_env}"
                    f'sh.Run {cmd}, 0, False\r\n'
                )
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(script)
                self.say("好，开机就来陪你", 3000)
            else:
                if os.path.exists(path):
                    os.remove(path)
                self.say("以后开机不自动来了", 3000)
        except Exception as err:
            self.say(f"设置失败：{err}", 5000)

    # ==================================================================
    # 托盘
    # ==================================================================

    def _make_tray_base(self):
        base = QPixmap(64, 64)
        base.fill(Qt.transparent)
        p = QPainter(base)
        if not self._pix.isNull():
            mode = Qt.FastTransformation if self.pixel_sharp else Qt.SmoothTransformation
            pic = self._pix.scaled(64, 64, Qt.KeepAspectRatio, mode)
            p.drawPixmap((64 - pic.width()) // 2, (64 - pic.height()) // 2, pic)
        else:
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(QPen(QColor(45, 22, 102), 3))
            p.setBrush(QColor(232, 136, 164))
            p.drawEllipse(QRectF(8, 8, 48, 48))
        p.end()
        return base

    def _refresh_tray_icon(self):
        if self.tray is None:
            return
        self._tray_base = self._make_tray_base()
        self._tray_key = None
        self._update_tray(force_tip=True)

    def _build_tray(self):
        self._tray_base = self._make_tray_base()
        self.tray = QSystemTrayIcon(QIcon(self._tray_base), self)
        self.tray.setToolTip("Claude + Codex 桌宠")
        self._tray_menu = QMenu()
        self._tray_menu.aboutToShow.connect(self._fill_tray_menu)
        self.tray.setContextMenu(self._tray_menu)
        self.tray.activated.connect(self._on_tray)
        self.tray.show()
        self._update_tray(force_tip=True)

    def _fill_tray_menu(self):
        # 每次打开都重新生成，勾选状态和额度数字才是最新的
        self._tray_menu.clear()
        fresh = self.build_menu()
        for act in fresh.actions():
            self._tray_menu.addAction(act)
        self._tray_keep = fresh

    def _update_tray(self, force_tip=False):
        if self.tray is None:
            return
        key = self.tracker.tray_key()
        if key != self._tray_key and self._tray_base is not None:
            self._tray_key = key
            pm = QPixmap(self._tray_base)
            if key in TRAY_RGB:
                p = QPainter(pm)
                p.setRenderHint(QPainter.Antialiasing, True)
                p.setPen(QPen(QColor(255, 255, 255), 4))
                p.setBrush(QColor(*TRAY_RGB[key]))
                p.drawEllipse(QRectF(38, 38, 24, 24))
                p.end()
            self.tray.setIcon(QIcon(pm))
        lines = [f"Claude + Codex · {STATES[self.state]['label']}", "Claude：" + self.usage.brief()]
        if self.codex_on:
            lines.append("Codex：" + self.codex.brief())
        for p in getattr(self, "providers", {}).values():
            if p.kind in ("claude", "codex"):
                continue
            st = p.state()
            if st["windows"]:
                lines.append(f"{st['name']}：{quota_providers.win_value_text(st['windows'][0])}")
        if self.tracker.sessions:
            lines.append(self._sessions_line())
        tip = "\n".join(lines)
        if tip != self._tray_tip or force_tip:
            self._tray_tip = tip
            self.tray.setToolTip(tip)

    def _on_tray(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            if self._boss_hidden:
                self.toggle_boss_hide()
                return
            self.open_panel()
        elif reason == QSystemTrayIcon.DoubleClick:
            if self._boss_hidden:
                self.toggle_boss_hide()
            self.show()
            self.raise_()
            self.reset_position()

    # ==================================================================
    # 调试（只有带着 CLAUDE_PET_DEBUG=1 启动才会收到）
    # ==================================================================

    def _debug(self, q):
        what = q.get("do")
        if what == "click":
            text = q.get("text") or ""
            for btn in self.card.frame.findChildren(QPushButton):
                if btn.text().split("\n")[0] == text and btn.isEnabled() and btn.isVisible():
                    btn.click()
                    return
        elif what == "snap":
            folder = data_path("debug")
            os.makedirs(folder, exist_ok=True)
            for name, w in (("pet", self), ("hud", self.hud), ("bubble", self.bubble),
                            ("card", self.card), ("panel", self.panel)):
                path = os.path.join(folder, name + ".png")
                if w is not None and w.isVisible():
                    w.grab().save(path)
                elif os.path.exists(path):
                    os.remove(path)
        elif what == "panel":
            self.open_panel(force_show=True, tab=int(q.get("tab") or 0))
        elif what == "hide_panel" and self.panel is not None:
            self.panel.hide()
        elif what == "restart":
            self.restart_app()

    # ==================================================================
    # 全局快捷键（老板键 / 快捷勿扰）
    # ==================================================================

    def _apply_hotkeys(self):
        if getattr(self, "hotkeys", None) is None:
            return
        self.hotkeys.register("boss", self.boss_key, self.toggle_boss_hide)
        self.hotkeys.register("dnd", self.dnd_key, self.toggle_dnd_quick)
        self.hotkeys.register("pet_hide", self.pet_hide_key, self.toggle_pet_only_hide)
        self.hotkeys.register("theme", self.theme_key, self.cycle_theme_quick)

    def set_hotkey(self, kind, spec):
        spec = str(spec or "").strip()
        if kind == "boss":
            self.boss_key = spec
            self.settings.setValue("hotkey_boss", spec)
            ok, msg = self.hotkeys.register("boss", spec, self.toggle_boss_hide)
        elif kind == "dnd":
            self.dnd_key = spec
            self.settings.setValue("hotkey_dnd", spec)
            ok, msg = self.hotkeys.register("dnd", spec, self.toggle_dnd_quick)
        elif kind == "pet_hide":
            self.pet_hide_key = spec
            self.settings.setValue("hotkey_pet_hide", spec)
            ok, msg = self.hotkeys.register("pet_hide", spec, self.toggle_pet_only_hide)
        elif kind == "theme":
            self.theme_key = spec
            self.settings.setValue("hotkey_theme", spec)
            ok, msg = self.hotkeys.register("theme", spec, self.cycle_theme_quick)
        else:
            return False, "未知快捷键类型"
        if not ok and spec:
            self.say(msg, 4500)
        return ok, msg

    def hotkey_status(self, kind):
        mgr = getattr(self, "hotkeys", None)
        return mgr.status(kind) if mgr is not None else {"spec": "", "ok": True, "error": ""}

    def toggle_boss_hide(self):
        """老板键：一键隐藏/恢复桌宠、气泡、审批卡、面板与顶部额度条（后台同步与钩子保持运行）。"""
        if not self._boss_hidden:
            self._boss_hidden = True
            self.bubble.dismiss()
            self.hud.hide()
            self.card.hide()
            if self.panel is not None:
                self.panel.hide()
            if getattr(self, "strip", None) is not None:
                self.strip.hide()
            self.hide()
        else:
            self._boss_hidden = False
            if not getattr(self, "_pet_only_hidden", False):
                self.show()
                self.raise_()
            if getattr(self, "strip", None) is not None:
                self.strip.apply_visibility()
            if not getattr(self, "_pet_only_hidden", False):
                self.say("我回来啦~", 2500)

    def set_pet_only_hidden(self, hidden):
        """仅隐藏桌宠角色本体（保留顶部灵动岛和看板入口，开会/写文档更清爽）。"""
        want = bool(hidden)
        self._pet_only_hidden = want
        if want:
            self.bubble.dismiss()
            self.hud.hide()
            self.hide()
        else:
            self._boss_hidden = False
            self.show()
            self.raise_()
            self.say("我出来啦~", 2200)
        if getattr(self, "strip", None) is not None and not self._boss_hidden:
            self.strip.apply_visibility()
        if self.panel is not None and self.panel.isVisible():
            self.panel.refresh()

    def toggle_pet_only_hide(self):
        self.set_pet_only_hidden(not getattr(self, "_pet_only_hidden", False))

    def cycle_theme_quick(self):
        """托盘或全局快捷键快速循环切换 4 套主题（浅粉 / 暗夜粉 / 玻璃深 / 玻璃浅）。"""
        from .common import THEME_LABELS, next_theme
        nxt = next_theme(get_theme())
        self.set_theme_mode(nxt)
        self.say(f"已切换主题：{THEME_LABELS.get(nxt, nxt)}", 2200)
        return nxt

    def toggle_dnd_quick(self):
        """快捷切换勿扰模式，共享屏幕或开会时一键静音。"""
        self._toggle("dnd", "dnd", not self.dnd)
        if self.dnd:
            self.bubble.dismiss()
            self.card.hide()
        else:
            self.say("已退出勿扰模式", 2500)
        if self.panel is not None and self.panel.isVisible():
            self.panel.refresh()

    # ==================================================================
    # 配置与皮肤一键备份 / 恢复
    # ==================================================================

    def _collect_settings_dict(self):
        out = {}
        try:
            for k in self.settings.allKeys():
                out[str(k)] = self.settings.value(k)
        except Exception:
            pass
        return out

    def export_backup_interactive(self, include_secrets=False):
        from PySide6.QtWidgets import QMessageBox
        default_name = f"claude-pet-backup-{time.strftime('%Y%m%d')}.zip"
        path, _ = QFileDialog.getSaveFileName(
            self.panel or self, "导出配置与皮肤备份", default_name, "备份压缩包 (*.zip)"
        )
        if not path:
            return False
        if not path.lower().endswith(".zip"):
            path += ".zip"
        try:
            manifest = backup.export_backup(
                path, data_dir=DATA_DIR, asset_dir=ASSET_DIR,
                settings_dict=self._collect_settings_dict(),
                include_secrets=bool(include_secrets),
            )
        except Exception as exc:
            QMessageBox.warning(self.panel or self, "导出失败", f"备份导出失败：{exc}")
            return False
        sec_note = "（含密钥）" if include_secrets else "（已脱敏，不含密钥）"
        self.say(f"已导出备份{sec_note}：{manifest.get('skin_count', 0)} 套皮肤", 4500)
        return True

    def import_backup_interactive(self):
        from PySide6.QtWidgets import QMessageBox
        path, _ = QFileDialog.getOpenFileName(
            self.panel or self, "选择 Claude Pet 备份包", "", "备份压缩包 (*.zip)"
        )
        if not path:
            return False
        reply = QMessageBox.question(
            self.panel or self,
            "导入恢复备份",
            "导入备份将覆盖当前设置、数据文件并合并自定义皮肤，是否继续？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return False
        try:
            if hasattr(self, "anim") and hasattr(self.anim, "release"):
                self.anim.release()
            res = backup.import_backup(path, data_dir=DATA_DIR, asset_dir=ASSET_DIR)
            for k, v in (res.get("settings") or {}).items():
                self.settings.setValue(k, v)
            self.settings.sync()
        except Exception as exc:
            if hasattr(self, "anim"):
                self.anim.reload()
                self._apply_state(self.state, force=True)
            QMessageBox.warning(self.panel or self, "导入失败", f"备份恢复失败：{exc}")
            return False
        # 立即热重载主题、玻璃透明度、台词/静音时段、皮肤、来源与快捷键
        new_theme = str(self.settings.value("theme", self.theme) or "light")
        self.set_theme_mode(new_theme)
        self.set_glass_opacity(self.settings.value("glass_opacity", self.glass_opacity))
        self.dialogue_pack = str(self.settings.value("dialogue_pack", "default") or "default")
        self.quiet_hours_on = self.settings.value("quiet_hours_on", False, type=bool)
        self.quiet_start_hour = int(self.settings.value("quiet_start_hour", 23) or 23) % 24
        self.quiet_end_hour = int(self.settings.value("quiet_end_hour", 8) or 8) % 24
        self.sound_done_path = str(self.settings.value("sound_done_path", "") or "")
        self.sound_waiting_path = str(self.settings.value("sound_waiting_path", "") or "")
        new_skin = str(self.settings.value("skin", self.skin) or "default")
        self.set_skin(new_skin)
        self.rebuild_providers()
        self.boss_key = str(self.settings.value("hotkey_boss", self.boss_key) or "")
        self.dnd_key = str(self.settings.value("hotkey_dnd", self.dnd_key) or "")
        self.pet_hide_key = str(self.settings.value("hotkey_pet_hide", self.pet_hide_key) or "")
        self.theme_key = str(self.settings.value("hotkey_theme", self.theme_key) or "")
        self._apply_hotkeys()
        if self.panel is not None:
            self.panel.refresh()
        self.play_once(
            "cheer",
            f"备份恢复完成（{res.get('data_count', 0)} 个数据 · {res.get('skin_files', 0)} 个皮肤文件）",
            hold_ms=4200,
        )
        return True

    # ==================================================================
    def quit_app(self):
        self._save_position()
        self._save_stats()
        self.settings.sync()
        self._drop_cards()
        self.bubble.dismiss()
        self.hud.hide()
        self.card.hide()
        if self.panel is not None:
            self.panel.hide()
        if getattr(self, "hotkeys", None) is not None:
            self.hotkeys.stop()
        self.usage.stop()
        self.codex.stop()
        for p in getattr(self, "providers", {}).values():
            p.stop()
        if getattr(self, "strip", None) is not None:
            self.strip.hide()
        if getattr(self, "sync_agent", None) is not None:
            self.sync_agent.stop()
        if self.sync is not None:
            self.sync.stop()
        else:
            self.sync_store.save()
        if getattr(self, "tray", None) is not None:
            self.tray.hide()
        self.server.stop()
        QApplication.quit()
