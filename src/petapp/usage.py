# -*- coding: utf-8 -*-
"""获取 Claude 额度并汇总本机 token 与估算费用。

两路数据，都在后台线程里跑，算好了用 Qt 信号交给主线程：

1. 额度：问 Anthropic 的用量接口（就是 Claude Code 里 /usage 用的那个），拿到
   5 小时窗口和本周的已用百分比、重置时间、附加额度、额外用量、本周用在哪。
   登录令牌按 环境变量 → ~/.claude/.credentials.json → Windows 凭据管理器 的
   顺序找（见 claude_auth.py），只读不写，只发给 api.anthropic.com。
   令牌过期或失效时，跑一次命令行版 Claude Code 的 /usage 兜底（见 usage_cli.py），
   顺带让 Claude Code 自己把令牌续上。
2. 用量：扫本机 ~/.claude/projects 下的对话记录，统计每天用了多少 token、
   按 API 标价相当于多少钱。只读本地文件，不联网。
"""

import datetime
import glob
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque

from PySide6.QtCore import QObject, Signal

from . import __version__, claude_auth, usage_cli
from .common import (claude_home, data_path, day_key, fmt_clock, fmt_money,
                     fmt_span, fmt_tokens, load_json, make_url_opener, parse_iso, save_json)

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
QUOTA_INTERVAL_S = 300      # 平时五分钟问一次
QUOTA_MIN_GAP_S = 45        # 再急也不比这更勤，免得被限流
STALE_SHOW_S = 30 * 60      # 超过半小时的旧额度不当成现在的数字显示
RATE_BACKOFF_MAX_S = 1800
CLI_MIN_GAP_S = 10 * 60     # 命令行兜底最多十分钟跑一次
QUOTA_FRESH_S = STALE_SHOW_S
SCAN_INTERVAL_S = 30        # 本地记录半分钟扫一次，只读新增的部分
TURN_DELAY_S = 1.5          # 一轮结束后等一下再算账，对话记录是异步写的
KEEP_DAYS = 62
READ_CHUNK = 4 << 20
CACHE_VERSION = 1

# ---------------------------------------------------------------------------
# 价格：美元 / 百万 token，(输入, 输出, 缓存读取)
# 缓存写入按输入价 ×1.25（5 分钟）和 ×2（1 小时）算，fast 模式整体 ×2。
# 要改就在 data/prices.json 里写同样格式的覆盖，比如 {"claude-opus-5-5": [4, 20, 0.2]}
# ---------------------------------------------------------------------------

PRICES = {
    "claude-fable-5-1": (10, 50, 0.25),
    "claude-mythos-5-1": (10, 50, 0.25),
    "claude-fable-5": (10, 50, 1.0),
    "claude-mythos-5": (10, 50, 1.0),
    "claude-opus-5-5": (4, 20, 0.20),
    "claude-opus-5": (5, 25, 0.50),
    "claude-opus-4-8": (5, 25, 0.50),
    "claude-opus-4-7": (5, 25, 0.50),
    "claude-opus-4-6": (5, 25, 0.50),
    "claude-opus-4-5": (5, 25, 0.50),
    "claude-opus-4-1": (15, 75, 1.50),
    "claude-opus-4": (15, 75, 1.50),
    "claude-sonnet-5-5": (2, 10, 0.20),
    "claude-sonnet-5": (2, 10, 0.20),
    "claude-sonnet-4-6": (3, 15, 0.30),
    "claude-sonnet-4-5": (3, 15, 0.30),
    "claude-sonnet-4": (3, 15, 0.30),
    "claude-3-7-sonnet": (3, 15, 0.30),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-haiku-4-5": (1, 5, 0.10),
    "claude-3-5-haiku": (0.8, 4, 0.08),
}
FAMILY_FALLBACK = (
    ("fable", (10, 50, 0.25)), ("mythos", (10, 50, 0.25)), ("opus", (5, 25, 0.50)),
    ("sonnet", (3, 15, 0.30)), ("haiku", (1, 5, 0.10)),
)

_DATE_SUFFIX = re.compile(r"-20\d{6}$")
_PRETTY = re.compile(r"claude-(opus|sonnet|haiku|fable|mythos)-(\d+)(?:-(\d+))?")
_PRETTY_OLD = re.compile(r"claude-(\d+)(?:-(\d+))?-(opus|sonnet|haiku)")


def normalize_model(model):
    m = str(model or "").lower().strip()
    m = m.split("[")[0].split("@")[0]
    i = m.find("claude-")
    if i > 0:
        m = m[i:]                      # 去掉 bedrock 之类的前缀
    return _DATE_SUFFIX.sub("", m)


def pretty_model(model):
    key = normalize_model(model)
    hit = _PRETTY.match(key)
    if hit:
        fam, a, b = hit.groups()
        return f"{fam.capitalize()} {a}.{b}" if b else f"{fam.capitalize()} {a}"
    hit = _PRETTY_OLD.match(key)
    if hit:
        a, b, fam = hit.groups()
        return f"{fam.capitalize()} {a}.{b}" if b else f"{fam.capitalize()} {a}"
    return key or "未知模型"


def load_price_overrides():
    out = {}
    raw = load_json(data_path("prices.json"), {}) or {}
    if isinstance(raw, dict):
        for key, val in raw.items():
            try:
                out[normalize_model(key)] = tuple(float(x) for x in list(val)[:3])
            except Exception:
                continue
    return out


def save_price_override(model, price, path=None):
    """把一个模型的价格（每百万 token：输入、输出、缓存读，美元）写进 data/prices.json。price=None 删掉。"""
    path = path or data_path("prices.json")
    raw = load_json(path, {}) or {}
    if not isinstance(raw, dict):
        raw = {}
    key = normalize_model(model)
    if price is None:
        raw.pop(key, None)
    else:
        raw[key] = [float(x) for x in list(price)[:3]]
    save_json(path, raw)
    return raw


def price_for(model, overrides):
    key = normalize_model(model)
    if key in overrides:
        return overrides[key]
    if key in PRICES:
        return PRICES[key]
    for k in sorted(PRICES, key=len, reverse=True):
        if key.startswith(k):
            return PRICES[k]
    for fam, price in FAMILY_FALLBACK:
        if fam in key:
            return price
    return None


def usage_cost(model, u, overrides):
    """一条回复的 token 数 [输入, 输出, 缓存读, 缓存写] 和按 API 价算的美元。"""
    inp = int(u.get("input_tokens") or 0)
    out = int(u.get("output_tokens") or 0)
    cr = int(u.get("cache_read_input_tokens") or 0)
    cw = int(u.get("cache_creation_input_tokens") or 0)
    cc = u.get("cache_creation") or {}
    w1 = int(cc.get("ephemeral_1h_input_tokens") or 0)
    w5 = int(cc.get("ephemeral_5m_input_tokens") or 0)
    if w1 + w5 < cw:
        w5 += cw - (w1 + w5)
    tokens = [inp, out, cr, w1 + w5]
    price = price_for(model, overrides)
    if price is None:
        return tokens, 0.0
    pin, pout, pcr = price
    if normalize_model(model).startswith("claude-haiku-5-5") and inp + cr + cw > 100_000:
        pin, pout, pcr = pin * 5, pout * 5, pcr * 5        # 长提示词的阶梯价
    cost = (inp * pin + out * pout + cr * pcr + w5 * pin * 1.25 + w1 * pin * 2.0) / 1e6
    if u.get("speed") == "fast":
        cost *= 2
    searches = (u.get("server_tool_use") or {}).get("web_search_requests") or 0
    cost += int(searches) * 0.01
    return tokens, cost


def cost_for_tokens(model, tok, cw1h=0, speed=None, overrides=None):
    """按 [输入, 输出, 缓存读, 缓存写] 算美元。返回 (美元, 有没有价格)。给同步中心用。"""
    inp, out, cr, cw = (list(tok) + [0, 0, 0, 0])[:4]
    u = {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cr,
         "cache_creation_input_tokens": cw,
         "cache_creation": {"ephemeral_1h_input_tokens": min(cw, cw1h or 0)}}
    if speed:
        u["speed"] = speed
    overrides = load_price_overrides() if overrides is None else overrides
    _, cost = usage_cost(model, u, overrides)
    return cost, price_for(model, overrides) is not None


# ---------------------------------------------------------------------------
# 本机对话记录
# ---------------------------------------------------------------------------

LOCAL_DEVICE = "这台电脑"


def extra_roots_path():
    return data_path("extra_roots.txt")


def load_extra_roots():
    """别的电脑同步 / 共享过来的对话记录文件夹。每行一个：名字=路径。"""
    out = []
    try:
        with open(extra_roots_path(), "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return out
    for line in lines:
        line = line.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        name, sep, path = line.partition("=")
        if not sep:
            name, path = "", line
        path = path.strip().strip('"')
        if path:
            out.append((name.strip() or os.path.basename(path.rstrip("\\/")) or "另一台电脑", path))
    return out


def save_extra_roots(roots):
    with open(extra_roots_path(), "w", encoding="utf-8") as fh:
        fh.write("# 别的电脑的 Claude Code 对话记录文件夹（那台电脑的 .claude\\projects），每行：名字=路径\n")
        for name, path in roots:
            fh.write(f"{name}={path}\n")


def context_window(model):
    """模型的上下文窗口有多大：带 [1m] 的和 5 代模型是一百万，其它二十万。"""
    m = str(model or "").lower()
    if "[1m]" in m or any(k in m for k in ("opus-5", "sonnet-5", "fable-5", "mythos")):
        return 1_000_000
    return 200_000


def cache_ttl(u):
    """这条回复写的提示词缓存能热多久（秒）：写了 1 小时缓存就是 3600，否则 300。"""
    cc = (u or {}).get("cache_creation") or {}
    if int(cc.get("ephemeral_5m_input_tokens") or 0) > 0:
        return 300
    if int(cc.get("ephemeral_1h_input_tokens") or 0) > 0:
        return 3600
    return 300


def desktop_app_roots(environ=None):
    """桌面版 Claude 的数据文件夹（Windows 是 %APPDATA%\\Claude）。"""
    environ = os.environ if environ is None else environ
    home = os.path.expanduser("~")
    roots = []
    if environ.get("APPDATA"):
        roots.append(os.path.join(environ["APPDATA"], "Claude"))
    roots += [os.path.join(home, "AppData", "Roaming", "Claude"),
              os.path.join(home, "Library", "Application Support", "Claude"),
              os.path.join(home, ".config", "Claude")]
    if environ.get("LOCALAPPDATA"):
        roots += glob.glob(os.path.join(environ["LOCALAPPDATA"], "Claude-Data", "claude_*"))
    out = []
    for r in roots:
        key = os.path.normcase(os.path.abspath(r))
        if os.path.isdir(r) and key not in {os.path.normcase(os.path.abspath(x)) for x in out}:
            out.append(r)
    return out


def transcript_roots(environ=None):
    """所有要扫的对话记录文件夹：命令行版的 projects，加上桌面版 Code / Cowork 自己存的。"""
    roots = [os.path.join(claude_home(), "projects")]
    for app in desktop_app_roots(environ):
        for kind in ("claude-code-sessions", "local-agent-mode-sessions"):
            base = os.path.join(app, kind)
            if not os.path.isdir(base):
                continue
            for sub in ("projects", "transcripts"):
                roots += glob.glob(os.path.join(base, "**", ".claude", sub), recursive=True)
    return roots


def desktop_titles(environ=None, cache=None):
    """桌面版侧边栏里的会话标题：claude-code-sessions/<账号>/<组织>/local_<id>.json 里的 {cliSessionId, title}。"""
    cache = {} if cache is None else cache
    out = {}
    for app in desktop_app_roots(environ):
        for path in glob.glob(os.path.join(app, "claude-code-sessions", "**", "local_*.json"), recursive=True):
            try:
                st = os.stat(path)
            except OSError:
                continue
            sig = (st.st_size, st.st_mtime)
            hit = cache.get(path)
            if hit is None or hit[0] != sig:
                data = load_json(path, {}) or {}
                sid = data.get("cliSessionId") if isinstance(data, dict) else None
                title = data.get("title") if isinstance(data, dict) else None
                hit = cache[path] = (sig, sid, str(title).strip()[:80] if title else "")
            if hit[1] and hit[2]:
                out[hit[1]] = hit[2]
    return out


def cleanup_period_days():
    """Claude Code 多少天后删除对话记录（只读 ~/.claude/settings.json，不改它）。默认 30。"""
    data = load_json(os.path.join(claude_home(), "settings.json"), {}) or {}
    try:
        return int(data.get("cleanupPeriodDays", 30))
    except (TypeError, ValueError):
        return 30


class TranscriptScanner:
    """增量扫描 ~/.claude/projects 下的对话记录。

    每个文件记住读到了哪个字节，下次只读新增的部分。同一条回复在记录里会按
    内容块拆成好几行，用 message.id 去重；分叉、续聊时复制过来的旧记录也不会
    重复算。结果存在 data/usage_cache.json，重启不用从头扫。
    """

    def __init__(self):
        self.root = os.path.join(claude_home(), "projects")
        self.extra_roots = load_extra_roots()
        self.roots = None          # None = 按 transcript_roots() 现找；测试里可以直接指定
        self.cache_path = data_path("usage_cache.json")
        self.overrides = load_price_overrides()
        self.files = {}       # 路径 -> {"pos": 读到哪, "last": 最后一条回复}
        self.days = {}        # 日期 -> 当天汇总
        self.seen = {}        # message.id -> 日期
        self.titles = {}      # 会话 -> 标题（自己起的 custom-title）
        self.ai_titles = {}   # 会话 -> 自动起的标题（ai-title）
        self.model_ids = {}   # 原始模型名 -> 显示名，价格表用
        self.side_titles = {} # 会话 -> 桌面版侧边栏标题，最后的兜底
        self._side_cache = {}
        self.places = {}      # 会话 -> 工作目录名，没标题时拿来当名字
        self.sess = {}        # 会话 -> [tokens, 美元]，用来算每一轮花了多少
        self.recent = []      # [时间, tokens, 美元]，只留最近 8 天，算额度窗口用
        self.marks = {}
        self.ctx = {}         # 会话 -> 最近一条回复的上下文占用 {tok, win, ts, ttl}，不存盘
        self.out_tok = {}     # 会话 -> 累计输出 token，算 tok/s 用，不存盘
        self.window_starts = {}
        self.ready = False
        self._load()

    # ---------------- 缓存 ----------------

    def _load(self):
        data = load_json(self.cache_path)
        if not isinstance(data, dict) or data.get("v") != CACHE_VERSION:
            return
        self.files = data.get("files") or {}
        self.days = data.get("days") or {}
        self.seen = data.get("seen") or {}
        self.titles = data.get("titles") or {}
        self.ai_titles = data.get("ai_titles") or {}
        self.model_ids = data.get("model_ids") or {}
        self.places = data.get("places") or {}
        self.sess = data.get("sess") or {}
        self.recent = data.get("recent") or []

    def save(self):
        # 每日汇总永久保留（Claude Code 默认 30 天后删记录，删了统计也不丢）；
        # 老日子只去掉逐会话的明细，省地方。去重用的 message.id 只留两个月。
        cutoff = day_key(time.time() - KEEP_DAYS * 86400)
        for k, v in self.days.items():
            if k < cutoff and v.get("sess"):
                v["sess"] = {}
        self.seen = {k: v for k, v in self.seen.items() if v >= cutoff}
        edge = time.time() - 8 * 86400
        self.recent = [r for r in self.recent if r[0] >= edge]
        self.files = {k: v for k, v in self.files.items() if os.path.exists(k)}
        alive = set()
        for d in self.days.values():
            alive.update(d.get("sess", {}))
        self.sess = {k: v for k, v in self.sess.items() if k in alive or k in self.marks}
        self.titles = {k: v for k, v in self.titles.items() if k in alive}
        self.ai_titles = {k: v for k, v in self.ai_titles.items() if k in alive}
        self.places = {k: v for k, v in self.places.items() if k in alive}
        save_json(self.cache_path, {
            "v": CACHE_VERSION, "files": self.files, "days": self.days, "seen": self.seen,
            "titles": self.titles, "ai_titles": self.ai_titles, "model_ids": self.model_ids,
            "places": self.places,
            "sess": self.sess, "recent": self.recent,
        })

    # ---------------- 扫描 ----------------

    def scan_all(self):
        changed = False
        old_edge = time.time() - KEEP_DAYS * 86400
        local = self.roots if self.roots is not None else transcript_roots()
        if self.roots is None:
            try:
                self.side_titles = desktop_titles(cache=self._side_cache)
            except Exception:
                pass
        for dev, root in [(LOCAL_DEVICE, x) for x in local] + list(self.extra_roots):
            try:
                paths = glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True)
            except OSError:
                continue            # 共享盘没连上之类的，下次再试
            for path in paths:
                key = os.path.normcase(os.path.abspath(path))
                info = self.files.get(key)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if info is not None and info.get("pos") == st.st_size:
                    continue
                if info is None and st.st_mtime < old_edge:
                    self.files[key] = {"pos": st.st_size, "last": None}
                    continue
                if self.scan_file(path, dev):
                    changed = True
        self.ready = True
        return changed

    def scan_session(self, path):
        """只扫一个会话：它自己的记录加上它派出去的子 agent 的记录。"""
        changed = self.scan_file(path)
        sub = os.path.join(os.path.splitext(path)[0], "subagents")
        for f in glob.glob(os.path.join(sub, "*.jsonl")):
            changed = self.scan_file(f) or changed
        return changed

    def scan_file(self, path, dev=LOCAL_DEVICE):
        key = os.path.normcase(os.path.abspath(path))
        info = self.files.get(key)
        if info is None:
            info = self.files[key] = {"pos": 0, "last": None}
        self._dev = dev
        try:
            size = os.path.getsize(path)
        except OSError:
            return False
        pos = int(info.get("pos") or 0)
        if size < pos:                      # 文件被重写了，从头来；有去重，不会重复算
            pos = 0
            info["last"] = None
        if size == pos:
            return False
        changed = False
        try:
            with open(path, "rb") as fh:
                fh.seek(pos)
                carry = b""
                while True:
                    chunk = fh.read(READ_CHUNK)
                    if not chunk:
                        break
                    buf = carry + chunk
                    end = buf.rfind(b"\n")
                    if end < 0:
                        carry = buf
                        continue
                    for line in buf[:end].split(b"\n"):
                        if line and self._line(line, info):
                            changed = True
                    pos += end + 1           # 最后半行没写完的留到下次
                    carry = buf[end + 1:]
        except OSError:
            pass
        info["pos"] = pos
        return changed

    def _line(self, line, info):
        if b'"type":"assistant"' in line:
            if b'"usage"' not in line:
                return False
            try:
                o = json.loads(line)
            except ValueError:
                return False
            return self._assistant(o, info)
        if b'"type":"custom-title"' in line or b'"type":"ai-title"' in line:
            try:
                o = json.loads(line)
            except ValueError:
                return False
            sid = o.get("sessionId")
            if o.get("type") == "custom-title":
                title, table = o.get("customTitle"), self.titles
            else:
                title, table = o.get("aiTitle"), self.ai_titles
            if sid and title:
                table[sid] = str(title).strip()[:80]
        return False

    def _assistant(self, o, info):
        if o.get("type") != "assistant":
            return False
        msg = o.get("message") or {}
        usage = msg.get("usage")
        if not isinstance(usage, dict):
            return False
        model = msg.get("model") or ""
        if model.startswith("<"):            # <synthetic> 这种是本地生成的，不花钱
            return False
        ts = parse_iso(o.get("timestamp")) or time.time()
        sid = o.get("sessionId") or ""
        key = msg.get("id") or o.get("requestId") or ""
        tok, cost = usage_cost(model, usage, self.overrides)
        if sid and not o.get("isSidechain"):
            # 上下文占用 = 这条回复读进去的全部提示词（输入 + 缓存读 + 缓存写）；压缩后自然变小
            self.ctx[sid] = {"tok": tok[0] + tok[2] + tok[3], "win": context_window(model),
                             "ts": ts, "ttl": cache_ttl(usage)}
        self._priced = price_for(model, self.overrides) is not None
        if model and model not in self.model_ids:
            self.model_ids[model] = pretty_model(model)
        cwd = o.get("cwd")
        if sid and cwd and sid not in self.places:
            self.places[sid] = re.split(r"[\\/]", str(cwd).rstrip("\\/"))[-1] or str(cwd)

        last = info.get("last")
        if key and last and last[0] == key:
            # 同一条回复的后续几行：只补上变大的那部分
            new_tok = [max(a, b) for a, b in zip(tok, last[1])]
            new_cost = max(cost, last[2])
            delta = [a - b for a, b in zip(new_tok, last[1])]
            dcost = new_cost - last[2]
            info["last"] = [key, new_tok, new_cost, last[3]]
            if any(delta) or dcost > 1e-12:
                self._add(last[3], model, sid, delta, dcost, 0)
                return True
            return False
        if key:
            if key in self.seen:
                return False
            self.seen[key] = day_key(ts)
        self._add(ts, model, sid, tok, cost, 1)
        info["last"] = [key, list(tok), cost, ts]
        return True

    def _add(self, ts, model, sid, tok, cost, msgs):
        lt = time.localtime(ts)
        day = time.strftime("%Y-%m-%d", lt)
        d = self.days.get(day)
        if d is None:
            d = self.days[day] = {"cost": 0.0, "in": 0, "out": 0, "cr": 0, "cw": 0, "msgs": 0,
                                  "models": {}, "sess": {}, "hours": [0.0] * 24, "htok": [0] * 24,
                                  "projects": {}, "unpriced": 0}
        inp, out, cr, cw = tok
        total = inp + out + cr + cw
        d["cost"] += cost
        d["in"] += inp
        d["out"] += out
        d["cr"] += cr
        d["cw"] += cw
        d["msgs"] += msgs
        d["hours"][lt.tm_hour] += cost
        d["htok"][lt.tm_hour] += total
        m = d["models"].setdefault(pretty_model(model), [0.0, 0, 0])
        m[0] += cost
        m[1] += total
        m[2] += msgs
        if not getattr(self, "_priced", True):
            d["unpriced"] = d.get("unpriced", 0) + total
        proj = self.places.get(sid) if sid else ""
        if proj:
            p = d.setdefault("projects", {}).setdefault(proj, [0.0, 0])
            p[0] += cost
            p[1] += total
        if sid:
            self.out_tok[sid] = self.out_tok.get(sid, 0) + out
            s = d["sess"].setdefault(sid, [0.0, 0])
            s[0] += cost
            s[1] += total
            st = self.sess.setdefault(sid, [0, 0.0])
            st[0] += total
            st[1] += cost
        dev = getattr(self, "_dev", LOCAL_DEVICE)
        v = d.setdefault("dev", {}).setdefault(dev, [0.0, 0])
        v[0] += cost
        v[1] += total
        self.recent.append([ts, total, cost])

    # ---------------- 汇总 ----------------

    def title_of(self, sid):
        return (self.titles.get(sid) or self.ai_titles.get(sid) or self.side_titles.get(sid)
                or self.places.get(sid) or (sid[:8] if sid else "未知会话"))

    def since(self, start):
        tok, cost = 0, 0.0
        for t, a, c in self.recent:
            if t >= start:
                tok += a
                cost += c
        return [tok, cost]

    def summary(self, ndays):
        today = datetime.date.today()
        keys = [(today - datetime.timedelta(days=i)).isoformat() for i in range(ndays)][::-1]
        return self.summary_keys(keys, hourly=(ndays == 1))

    def summary_month(self):
        today = datetime.date.today()
        keys = [today.replace(day=i).isoformat() for i in range(1, today.day + 1)]
        return self.summary_keys(keys)

    def summary_all(self):
        if not self.days:
            return self.summary_keys([])
        first = datetime.date.fromisoformat(min(self.days))
        today = datetime.date.today()
        n = (today - first).days + 1
        keys = [(first + datetime.timedelta(days=i)).isoformat() for i in range(max(1, n))]
        out = self.summary_keys(keys)
        out["series"] = out["series"][-90:]          # 图表只画最近 90 天
        out["since"] = keys[0]
        return out

    def summary_keys(self, keys, hourly=False):
        tot = {"cost": 0.0, "in": 0, "out": 0, "cr": 0, "cw": 0, "msgs": 0, "unpriced": 0}
        models, sess, projects, series, devs = {}, {}, {}, [], {}
        for day in keys:
            d = self.days.get(day)
            if not d:
                series.append([day, 0.0, 0])
                continue
            for f in tot:
                tot[f] += d.get(f, 0)
            series.append([day, d["cost"], d["in"] + d["out"] + d["cr"] + d["cw"]])
            for name, vals in d["models"].items():
                m = models.setdefault(name, [0.0, 0, 0])
                m[0] += vals[0]
                m[1] += vals[1]
                m[2] += vals[2]
            for sid, vals in d["sess"].items():
                s = sess.setdefault(sid, [0.0, 0])
                s[0] += vals[0]
                s[1] += vals[1]
            for name, vals in (d.get("projects") or {}).items():
                p = projects.setdefault(name, [0.0, 0])
                p[0] += vals[0]
                p[1] += vals[1]
            for name, vals in (d.get("dev") or {}).items():
                v = devs.setdefault(name, [0.0, 0])
                v[0] += vals[0]
                v[1] += vals[1]
        tot["devices"] = sorted(([name, v[0], v[1]] for name, v in devs.items()), key=lambda r: -r[1])
        tot["tokens"] = tot["in"] + tot["out"] + tot["cr"] + tot["cw"]
        prompt = tot["in"] + tot["cr"] + tot["cw"]
        tot["cache_hit"] = (tot["cr"] / prompt) if prompt else None
        tot["models"] = sorted(([name, v[0], v[1], v[2]] for name, v in models.items()), key=lambda r: -r[1])
        tot["sessions"] = sorted(([sid, self.title_of(sid), v[0], v[1]] for sid, v in sess.items()),
                                 key=lambda r: -r[2])[:8]
        tot["projects"] = sorted(([name, v[0], v[1]] for name, v in projects.items()), key=lambda r: -r[2])[:8]
        tot["nsessions"] = len(sess)
        tot["series"] = series
        if hourly and keys:
            d = self.days.get(keys[-1]) or {}
            tot["hours"] = list(d.get("hours") or [0.0] * 24)
            tot["htok"] = list(d.get("htok") or [0] * 24)
        return tot

    def activity(self, today=None):
        """一年活跃热力图：最近 371 天每天的 token 数，加上连续使用天数。"""
        today = today or datetime.date.today()
        days = []
        for i in range(370, -1, -1):
            k = (today - datetime.timedelta(days=i)).isoformat()
            d = self.days.get(k)
            days.append([k, (d["in"] + d["out"] + d["cr"] + d["cw"]) if d else 0])
        cur = 0
        for k, t in reversed(days):
            if t > 0:
                cur += 1
            elif k == today.isoformat():
                continue                  # 今天还没用不算断
            else:
                break
        best = run = 0
        for k in sorted(self.days):
            d = self.days[k]
            used = d["in"] + d["out"] + d["cr"] + d["cw"] > 0
            if used and run and prev_day == datetime.date.fromisoformat(k) - datetime.timedelta(days=1):
                run += 1
            elif used:
                run = 1
            else:
                run = 0
            prev_day = datetime.date.fromisoformat(k)
            best = max(best, run)
        return {"days": days, "streak": cur, "best": max(best, cur),
                "active": sum(1 for _, t in days if t > 0)}

    def session_detail(self, sid):
        """一个会话的明细：每天花了多少、在哪个项目、什么标题。"""
        days = []
        for day in sorted(self.days):
            v = (self.days[day].get("sess") or {}).get(sid)
            if v:
                days.append([day, v[0], v[1]])
        total = self.sess.get(sid) or [sum(d[2] for d in days), sum(d[1] for d in days)]
        return {"title": self.title_of(sid), "project": self.places.get(sid, ""),
                "tokens": total[0], "cost": total[1], "days": days[-14:]}

    def price_rows(self):
        rows = []
        for raw, pretty in sorted(self.model_ids.items(), key=lambda kv: kv[1]):
            price = price_for(raw, self.overrides)
            rows.append([normalize_model(raw), pretty, list(price) if price else None,
                         normalize_model(raw) in self.overrides])
        return rows

    def _days_compact(self):
        out = {}
        for k, d in self.days.items():
            inp = int(d.get("in", 0))
            out_t = int(d.get("out", 0))
            cr = int(d.get("cr", 0))
            cw = int(d.get("cw", 0))
            out[k] = {
                "tokens": inp + out_t + cr + cw,
                "cost": float(d.get("cost", 0.0)),
                "in": inp, "out": out_t, "cr": cr, "cw": cw,
                "msgs": int(d.get("msgs", 0)),
                "models": {m: [float(v[0]), int(v[1]), int(v[2])] for m, v in (d.get("models") or {}).items()},
            }
        return out

    def build_snapshot(self):
        snap = {"ready": self.ready, "at": time.time(),
                "r1": self.summary(1), "r7": self.summary(7), "r30": self.summary(30),
                "rmonth": self.summary_month(), "rall": self.summary_all(),
                "activity": self.activity(), "days": self._days_compact(),
                "win": {}, "prices": self.price_rows()}
        try:
            snap["cleanup_days"] = cleanup_period_days()
        except Exception:
            snap["cleanup_days"] = 30
        sids = {r[0] for k in ("r1", "r7", "r30", "rmonth", "rall") for r in snap[k]["sessions"]}
        snap["detail"] = {sid: self.session_detail(sid) for sid in sids}
        for key, start in list(self.window_starts.items()):
            snap["win"][key] = self.since(start)
        return snap


# ---------------------------------------------------------------------------
# 额度接口
# ---------------------------------------------------------------------------

WINDOW_LABELS = {
    "five_hour": "5 小时",
    "seven_day": "本周 · 全部模型",
    "seven_day_opus": "本周 · Opus",
    "seven_day_sonnet": "本周 · Sonnet",
    "seven_day_cowork": "本周 · Cowork",
    "seven_day_oauth_apps": "本周 · 第三方应用",
}
LIMIT_KINDS = {"session": "five_hour", "weekly_all": "seven_day"}
MIX_NAMES = {"Claude Code": "Claude Code", "Chats": "聊天", "Cowork": "Cowork", "Other": "其它"}


# 出错的种类，界面按这个说人话
ERROR_KINDS = {
    "login": "需要登录",
    "none": "需要登录",
    "expired": "登录过期",
    "net": "网络问题",
    "rate": "被限流",
    "server": "接口出错",
}


LOGIN_HINT = "命令行版 Claude Code 没登录，拿不到额度。在终端里运行 claude auth login 登录一次就好"


class QuotaHistory:
    """额度走势：每次拿到新额度记一笔 [时间, 5 小时已用, 本周已用, 本周重置时间]，留 30 天，存 data/quota_history.json。"""

    KEEP_S = 30 * 86400
    GAP_S = 4 * 60

    def __init__(self, path=None):
        self.path = path or data_path("quota_history.json")
        raw = load_json(self.path, []) or []
        self.points = [list(p) for p in raw if isinstance(p, list) and len(p) >= 4]

    def add(self, t, five, week, week_reset):
        if self.points and t - self.points[-1][0] < self.GAP_S and self.points[-1][2] == week:
            self.points[-1] = [t, five, week, week_reset]
        else:
            self.points.append([t, five, week, week_reset])
        self.points = [p for p in self.points if t - p[0] < self.KEEP_S]
        try:
            save_json(self.path, self.points)
        except Exception:
            pass

    def daily(self, ndays=14, today=None):
        """最近几天每天的最高值：[[日期, 5 小时最高, 本周最高]]，没数据的天是 None。"""
        today = today or datetime.date.today()
        peaks = {}
        for t, five, week, _r in self.points:
            k = day_key(t)
            cur = peaks.setdefault(k, [None, None])
            if five is not None:
                cur[0] = five if cur[0] is None else max(cur[0], five)
            if week is not None:
                cur[1] = week if cur[1] is None else max(cur[1], week)
        out = []
        for i in range(ndays - 1, -1, -1):
            k = (today - datetime.timedelta(days=i)).isoformat()
            five, week = peaks.get(k, [None, None])
            out.append([k, five, week])
        return out

    def predict_week(self, used, reset, now=None):
        """照最近一天的速度，本周额度还有多少秒用完。算不出来返回 None。"""
        now = time.time() if now is None else now
        pts = [(t, w) for t, _f, w, r in self.points
               if w is not None and abs((r or 0) - (reset or 0)) < 3600 and now - t < 86400]
        if len(pts) < 2 or used >= 100:
            return None
        (t0, u0), (t1, u1) = pts[0], pts[-1]
        if t1 - t0 < 3600 or u1 <= u0:
            return None
        return (100.0 - used) / ((u1 - u0) / (t1 - t0))


class QuotaError(Exception):
    def __init__(self, kind, text, retry_after=None):
        super().__init__(text)
        self.kind = kind
        self.text = text
        self.retry_after = retry_after

    @property
    def short(self):
        return ERROR_KINDS.get(self.kind, "额度拿不到")


def read_credentials():
    """老接口：返回 {"token", "expires", "plan", "source"}，没有就 None。"""
    cred = claude_auth.find()
    if cred is None:
        return None
    return {"token": cred.token, "expires": cred.expires, "plan": cred.plan, "source": cred.source}


def next_backoff(prev, retry_after=None):
    """被限流后下次多久再问：翻倍，最多半小时；接口说了等多久就至少等那么久。"""
    wait = min(max(QUOTA_INTERVAL_S, prev * 2), RATE_BACKOFF_MAX_S)
    if retry_after:
        wait = max(wait, min(float(retry_after), RATE_BACKOFF_MAX_S))
    return wait


def _money(obj):
    if obj is None:
        return None
    if isinstance(obj, (int, float)):
        return float(obj)
    if isinstance(obj, dict) and "amount_minor" in obj:
        try:
            return obj["amount_minor"] / (10 ** int(obj.get("exponent", 2)))
        except Exception:
            return None
    return None


def parse_quota(data, plan=""):
    windows, money = [], []
    for key, val in data.items():
        if not isinstance(val, dict) or "utilization" not in val:
            continue
        if val.get("limit_dollars") is not None:
            limit = float(val["limit_dollars"])
            used = float(val.get("used_dollars") or 0)
            rem = val.get("remaining_dollars")
            money.append({"key": key, "label": "附加额度", "limit": limit, "used": used,
                          "remaining": float(rem) if rem is not None else max(0.0, limit - used),
                          "resets_at": parse_iso(val.get("resets_at"))})
            continue
        if val.get("utilization") is None:
            continue
        windows.append({"key": key, "label": WINDOW_LABELS.get(key, "其它限额"),
                        "used": float(val["utilization"]), "resets_at": parse_iso(val.get("resets_at"))})
    if not windows:
        for item in data.get("limits") or []:
            key = LIMIT_KINDS.get(item.get("kind"), item.get("kind") or "other")
            if item.get("percent") is None:
                continue
            windows.append({"key": key, "label": WINDOW_LABELS.get(key, "其它限额"),
                            "used": float(item["percent"]), "resets_at": parse_iso(item.get("resets_at"))})
    order = list(WINDOW_LABELS)
    windows.sort(key=lambda w: order.index(w["key"]) if w["key"] in order else 99)

    extra = data.get("extra_usage") or {}
    spend = data.get("spend") or {}
    extra_info = {
        "enabled": bool(extra.get("is_enabled") or spend.get("enabled")),
        "used": _money(spend.get("used")),
        "limit": _money(spend.get("limit")),
        "reached": bool(extra.get("spend_limit_reached")),
    }
    rows = (data.get("seven_day_breakdown") or {}).get("rows") or []
    mix = [[MIX_NAMES.get(r.get("display_name"), r.get("display_name") or r.get("key") or "其它"),
            float(r.get("percent") or 0)] for r in rows]
    return {"fetched_at": time.time(), "source": "api", "plan": plan, "windows": windows,
            "money": money, "extra": extra_info, "breakdown": mix}


def _retry_after(err):
    try:
        val = err.headers.get("Retry-After") if err.headers else None
        return float(val) if val else None
    except (TypeError, ValueError):
        return None


def fetch_quota_api(cred, opener=None):
    """拿一份令牌问一次额度接口。401/403 抛 kind="unauthorized"，由上一层决定怎么办。"""
    opener = opener or make_url_opener()
    req = urllib.request.Request(USAGE_URL, headers={
        "Authorization": "Bearer " + cred.token,
        "anthropic-beta": "oauth-2025-04-20",
        "Accept": "application/json",
        "User-Agent": f"claude-pet/{__version__}",
    })
    try:
        with opener(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        if err.code in (401, 403):
            raise QuotaError("unauthorized", "登录令牌失效了")
        if err.code == 429:
            raise QuotaError("rate", "问得太勤被限流了，过一会儿再试", _retry_after(err))
        raise QuotaError("server", f"额度接口返回了 {err.code}")
    except (urllib.error.URLError, OSError, ValueError):
        raise QuotaError("net", "连不上 Anthropic，看看网络")
    if not isinstance(data, dict):
        raise QuotaError("server", "额度接口返回的东西看不懂")
    snap = parse_quota(data, cred.plan)
    snap["cred_source"] = cred.source
    return snap


class QuotaFetcher:
    """决定这一次从哪儿拿额度：先用令牌问接口，不行再用命令行兜底。

    - 令牌没过期：直接问接口。
    - 接口说 401：重新读一遍凭据（Claude Code 可能刚续过），换了新令牌就再问一次。
    - 没登录 / 过期 / 401 换不来新令牌 / 快过期：如果允许兜底，跑一次命令行版 /usage；
      Claude Code 启动时会自己续期，所以下一轮通常就能用新令牌了。
    - 网络问题、限流：不跑命令行（它也会撞上同样的问题），按原样报错。
    """

    def __init__(self, finder=None, api=None, cli=None, clock=None):
        self.finder = finder or claude_auth.find
        self.api = api or fetch_quota_api
        self.cli = cli or usage_cli.fetch
        self.clock = clock or time.time
        self.cli_allowed = True
        self.last_cli_at = 0.0
        self.last_source = ""         # 上一次成功用的是哪个凭据来源 / 命令行

    def _try_cli(self, reason_err):
        now = self.clock()
        if not self.cli_allowed:
            raise reason_err
        if now - self.last_cli_at < CLI_MIN_GAP_S:
            raise reason_err
        self.last_cli_at = now
        try:
            snap = self.cli()
        except usage_cli.CliError as err:
            raise QuotaError(reason_err.kind, f"{reason_err.text}；命令行兜底也没拿到（{err}）")
        snap["cred_source"] = "cli"
        return snap

    def fetch(self):
        now = self.clock()
        cred = self.finder()
        if cred is None:
            return self._done(self._try_cli(QuotaError(
                "login", LOGIN_HINT)))
        if cred.expired(now):
            return self._done(self._try_cli(QuotaError(
                "expired", "登录过期了，用一下 Claude Code 它会自己续上")))
        if cred.expires_soon(now) and cred.source != "env" and self.cli_allowed \
                and now - self.last_cli_at >= CLI_MIN_GAP_S:
            # 快过期了：借命令行让 Claude Code 自己续期，顺便拿额度；失败就照常问接口
            try:
                return self._done(self._try_cli(QuotaError("expired", "登录快过期了")))
            except QuotaError:
                pass
        try:
            return self._done(self.api(cred))
        except QuotaError as err:
            if err.kind != "unauthorized":
                raise
        # 401：被动刷新一次——重新读凭据，令牌换了就再试
        fresh = self.finder()
        if fresh is not None and not fresh.expired(now) and fresh.fingerprint() != cred.fingerprint():
            try:
                return self._done(self.api(fresh))
            except QuotaError as err:
                if err.kind != "unauthorized":
                    raise
        return self._done(self._try_cli(QuotaError(
            "expired", "登录令牌失效了，用一下 Claude Code 它会自己续上")))

    def _done(self, snap):
        self.last_source = snap.get("cred_source") or ""
        return snap


def fetch_quota():
    """老接口：问一次额度，失败抛 QuotaError。没登录时直接说怎么登录，不跑命令行。"""
    fetcher = QuotaFetcher()
    if fetcher.finder() is None:
        raise QuotaError("none", LOGIN_HINT)
    return fetcher.fetch()


# ---------------------------------------------------------------------------
# 给界面用的总入口
# ---------------------------------------------------------------------------

class UsageHub(QObject):
    quota_changed = Signal()
    local_changed = Signal()
    turn_cost = Signal(str, dict)       # 会话 id, {"tokens", "cost", "seconds"}
    remote_changed = Signal()           # 同步中心收到别的电脑的数据了

    def __init__(self, fetch_quota=True, cli_fallback=True, fetcher=None):
        super().__init__()
        self.scanner = TranscriptScanner()
        self.fetch_enabled = bool(fetch_quota)
        self.fetcher = fetcher or QuotaFetcher()
        self.fetcher.cli_allowed = bool(cli_fallback)
        self.quota = None
        self.quota_error = ""
        self.error_kind = ""                 # login / expired / net / rate / server，界面按这个区分
        self.history = deque(maxlen=240)     # (时间, 5 小时已用, 重置时间)，用来估速度
        self.long_history = QuotaHistory()   # 30 天的额度走势
        self.local = {}
        self._stop = False
        self._recompute = True
        self._qwake = threading.Event()
        self._swake = threading.Event()
        self._qdue = 0.0
        self._last_fetch = 0.0
        self._tasks = []
        self._tlock = threading.Lock()
        self._threads = []
        calib = load_json(data_path("calib.json"))
        self.calib = calib if isinstance(calib, dict) else {}
        cached = load_json(data_path("quota.json"))
        if isinstance(cached, dict) and isinstance(cached.get("windows"), list):
            self.quota = cached
            for item in cached.get("history") or []:
                if isinstance(item, list) and len(item) == 3:
                    self.history.append(tuple(item))
            self._set_window_starts(cached)

    # ---------------- 生命周期 ----------------

    def start(self):
        for target in (self._scan_loop, self._quota_loop):
            t = threading.Thread(target=target, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self):
        self._stop = True
        self._qwake.set()
        self._swake.set()
        if self._threads:
            self._threads[0].join(timeout=3)

    def refresh_quota(self, force=False):
        now = time.time()
        due = now if force else max(now, self._last_fetch + QUOTA_MIN_GAP_S)
        if force or due < self._qdue:
            self._qdue = due
        self._qwake.set()

    def set_fetch_enabled(self, on):
        self.fetch_enabled = bool(on)
        if on:
            self.refresh_quota(force=True)

    def set_price(self, model, price):
        """改一个模型的价格。只影响以后读到的回复，已经算过的不重算（旧记录可能已被删）。"""
        save_price_override(model, price)
        self.scanner.overrides = load_price_overrides()
        self._recompute = True
        self._swake.set()

    def set_cli_fallback(self, on):
        self.fetcher.cli_allowed = bool(on)
        if on and self.error_kind in ("login", "expired"):
            self.fetcher.last_cli_at = 0.0
            self.refresh_quota(force=True)

    def source_text(self):
        """额度是从哪儿来的，说给人听。"""
        q = self.quota or {}
        src = q.get("source")
        if src == "statusline":
            return "命令行状态栏"
        if src == "cli" or q.get("cred_source") == "cli":
            return "命令行 /usage 兜底"
        cred = q.get("cred_source")
        if cred:
            return "Anthropic（令牌来自" + claude_auth.SOURCE_LABELS.get(cred, cred) + "）"
        return "Anthropic"

    def signin_note(self, now=None):
        """命令行 /usage 说登录快到期了，就给一句"快要重新登录"的提醒。"""
        return usage_cli.signin_note((self.quota or {}).get("signin_warning"), now)

    def error_short(self):
        return ERROR_KINDS.get(self.error_kind, "额度拿不到") if self.quota_error else ""

    def mark_turn(self, sid, path):
        with self._tlock:
            self._tasks.append([time.time(), "mark", sid, path, None])
        self._swake.set()

    def finish_turn(self, sid, path, seconds):
        with self._tlock:
            self._tasks.append([time.time() + TURN_DELAY_S, "turn", sid, path, seconds])
        self._swake.set()

    def update_from_statusline(self, rl):
        """命令行版状态栏带来的官方额度数字，比定时问接口更新，直接拿来用。"""
        now = time.time()
        snap = dict(self.quota or {"money": [], "extra": {}, "breakdown": [], "plan": ""})
        wins = {w["key"]: dict(w) for w in snap.get("windows", [])}
        changed = False
        for key in ("five_hour", "seven_day"):
            src = rl.get(key) or {}
            used = src.get("used_percentage")
            if used is None:
                continue
            w = wins.setdefault(key, {"key": key, "label": WINDOW_LABELS[key]})
            w["used"] = float(used)
            if src.get("resets_at"):
                w["resets_at"] = float(src["resets_at"])
            changed = True
        if not changed:
            return
        order = list(WINDOW_LABELS)
        snap["windows"] = sorted(wins.values(), key=lambda w: order.index(w["key"]) if w["key"] in order else 99)
        snap["fetched_at"] = now
        snap["source"] = "statusline"
        five = wins.get("five_hour")
        if five:
            self.history.append((now, five["used"], five.get("resets_at") or 0))
        self.quota = snap
        self._set_window_starts(snap)
        self.quota_changed.emit()

    # ---------------- 查询 ----------------

    def quota_fresh(self):
        return self.quota_age() < QUOTA_FRESH_S

    def stale_note(self):
        """额度数字不能信的时候，给界面一句解释；能信就返回空。"""
        if self.quota_fresh():
            return ""
        why = self.quota_error or "额度数据还没拿到"
        if self.quota and self.quota.get("fetched_at"):
            why += f"（上次更新是{fmt_span(self.quota_age())}前，旧数字不显示了）"
        return why

    def hud_note(self):
        if self.quota_fresh():
            return ""
        if self.error_kind in ("login", "none"):
            return "需要登录"
        if self.error_kind == "expired":
            return "登录过期"
        if "没登录" in self.quota_error:
            return "需要登录"
        if "令牌" in self.quota_error:
            return "登录过期"
        return "额度拿不到" if self.quota_error else "额度 ?"

    def set_extra_roots(self, roots):
        save_extra_roots(roots)
        self.scanner.extra_roots = list(roots)
        self._swake.set()

    def window(self, key, now=None):
        """一个额度窗口现在该怎么显示。

        - 数据超过半小时：返回 None，旧数字不拿出来冒充现在的（界面用 stale_note 解释）。
        - 过了重置时间：已用归零，after_reset=True（界面显示"已重置，等刷新"）。
        """
        now = time.time() if now is None else now
        age = self.quota_age(now)
        if age >= STALE_SHOW_S:
            return None
        for w in (self.quota or {}).get("windows", []):
            if w.get("key") == key:
                out = dict(w)
                out["age"] = age
                reset = out.get("resets_at")
                if reset and reset < now:
                    out["used"] = 0.0             # 过了重置时间，旧数字就不算了
                    out["after_reset"] = True
                    out["resets_at"] = None
                return out
        return None

    def windows(self):
        out = []
        for w in (self.quota or {}).get("windows", []):
            x = self.window(w.get("key"))
            if x:
                out.append(x)
        return out

    def quota_age(self, now=None):
        if not self.quota:
            return float("inf")
        now = time.time() if now is None else now
        return max(0.0, now - (self.quota.get("fetched_at") or 0))

    def age_text(self, now=None):
        """"X 分钟前的数据"；刚拿到的返回空字符串。"""
        age = self.quota_age(now)
        if age == float("inf") or age < 90:
            return ""
        return fmt_span(age) + "前的数据"

    def local_window(self, key):
        return ((self.local or {}).get("win") or {}).get(key)

    def predict(self, key="five_hour"):
        """照最近一个多小时的速度，还有多少秒用完。算不出来返回 None。"""
        w = self.window(key)
        if key == "seven_day":
            if not w or w.get("after_reset"):
                return None
            return self.long_history.predict_week(w["used"], w.get("resets_at"))
        if key != "five_hour" or not w or w.get("after_reset") or w["used"] >= 100:
            return None
        now = time.time()
        reset = w.get("resets_at") or 0
        pts = [(t, u) for t, u, r in self.history if abs((r or 0) - reset) < 300 and now - t < 75 * 60]
        if len(pts) < 2:
            return None
        (t0, u0), (t1, u1) = pts[0], pts[-1]
        if t1 - t0 < 8 * 60 or u1 <= u0:
            return None
        return (100.0 - u1) / ((u1 - u0) / (t1 - t0))

    def _window_ratio(self, key, min_used):
        w = self.window(key)
        win = self.local_window(key)
        if not w or not win or w.get("after_reset") or w["used"] < min_used or win[1] < 0.5:
            return None
        return win[1] / w["used"]

    def _learn(self):
        """记下每个额度窗口里"本机花的钱 / 已用百分比"。
        别的设备也在用的时候这个比值会偏低，所以取历史上最高的那次当作 1% 的真实价值。"""
        changed = False
        for key in ("five_hour", "seven_day"):
            ratio = self._window_ratio(key, 10)
            w = self.window(key)
            if ratio is None or not w or not w.get("resets_at"):
                continue
            book = self.calib.setdefault(key, {})
            wid = str(int(w["resets_at"] // 600))
            if ratio > book.get(wid, 0.0):
                book[wid] = ratio
                for old in sorted(book, key=int)[:-30]:
                    del book[old]
                changed = True
        if changed:
            save_json(data_path("calib.json"), self.calib)

    def cost_per_percent(self, key="five_hour"):
        """这个额度的 1% 大约值多少美元（按 API 价）。"""
        book = self.calib.get(key) or {}
        cur = self._window_ratio(key, 5)
        vals = list(book.values()) + ([cur] if cur else [])
        return max(vals) if vals else None

    def other_share(self, key="five_hour"):
        """已用的百分比里，大约有多少不是这台电脑用的。返回 (本机约占, 别处约占)，看不出来返回 None。"""
        w = self.window(key)
        per = self.cost_per_percent(key)
        win = self.local_window(key)
        if not w or w.get("after_reset") or not per or win is None or w["used"] < 5:
            return None
        local = min(w["used"], win[1] / per)
        other = w["used"] - local
        if other < max(3.0, 0.2 * w["used"]):
            return None
        return local, other

    def brief(self):
        parts = []
        f = self.window("five_hour")
        w = self.window("seven_day")
        if f:
            parts.append(f"5h 已用 {f['used']:.0f}%")
        if w:
            parts.append(f"本周 {w['used']:.0f}%")
        return " · ".join(parts) or self.hud_note() or "额度还没拿到"

    def tooltip(self):
        lines = []
        now = time.time()
        for key in ("five_hour", "seven_day"):
            w = self.window(key)
            if not w:
                continue
            line = f"{w['label']}：已用 {w['used']:.0f}%"
            if w.get("resets_at"):
                line += f"，{fmt_clock(w['resets_at'])} 重置（还有 {fmt_span(w['resets_at'] - now)}）"
            lines.append(line)
        eta = self.predict()
        f = self.window("five_hour")
        if eta and f and f.get("resets_at") and eta < f["resets_at"] - now:
            lines.append(f"照现在的速度，大约 {fmt_span(eta)} 后用完")
        weta = self.predict("seven_day")
        wk = self.window("seven_day")
        if weta and wk and wk.get("resets_at") and weta < wk["resets_at"] - now:
            lines.append(f"照这一天的速度，本周额度大约 {fmt_span(weta)} 后用完")
        today = (self.local or {}).get("r1") or {}
        if today.get("tokens"):
            lines.append(f"今天 {fmt_tokens(today['tokens'])} tokens，按 API 价约 {fmt_money(today.get('cost', 0))}")
        if self.stale_note():
            lines.append(self.stale_note())
        elif self.quota and self.age_text():
            lines.append(f"（{self.age_text()}，来自{self.source_text()}）")
        if self.quota_error and not self.stale_note():
            lines.append(f"{self.error_short()}：{self.quota_error}")
        if self.signin_note():
            lines.append("快要重新登录了：" + self.signin_note())
        lines.append("点一下打开用量面板")
        return "\n".join(lines)

    def cli_summary(self):
        lines = []
        for w in self.windows():
            s = f"{w['label']}：已用 {w['used']:.0f}%，还剩 {max(0, 100 - w['used']):.0f}%"
            if w.get("resets_at"):
                s += f"，{fmt_clock(w['resets_at'])} 重置"
            lines.append(s)
        for m in ((self.quota or {}).get("money", []) if self.quota_fresh() else []):
            lines.append(f"{m['label']}：剩 {fmt_money(m['remaining'])} / {fmt_money(m['limit'])}")
        today = (self.local or {}).get("r1") or {}
        if today:
            lines.append(f"今天：{fmt_tokens(today.get('tokens', 0))} tokens，按 API 价约 {fmt_money(today.get('cost', 0))}")
        if self.stale_note() or self.quota_error:
            lines.append(f"（{self.stale_note() or self.quota_error}）")
        return {"lines": lines, "brief": self.brief(), "fetched_at": (self.quota or {}).get("fetched_at"),
                "fresh": self.quota_fresh()}

    # ---------------- 后台：额度 ----------------

    def _set_window_starts(self, snap):
        starts = {}
        for w in snap.get("windows", []):
            reset = w.get("resets_at")
            if not reset:
                continue
            if w["key"] == "five_hour":
                starts["five_hour"] = reset - 5 * 3600
            elif w["key"] == "seven_day":
                starts["seven_day"] = reset - 7 * 86400
        self.scanner.window_starts = starts
        self._recompute = True
        self._swake.set()

    def _next_due(self, snap, base=None, now=None):
        """下次什么时候问：默认 base 秒后；如果中间有窗口到点重置，重置后 20 秒就再问一次。"""
        now = time.time() if now is None else now
        due = now + (QUOTA_INTERVAL_S if base is None else base)
        for w in (snap or {}).get("windows", []):
            reset = w.get("resets_at")
            if reset and now < reset + 20 < due:
                due = reset + 20
        return due

    def _quota_once(self, backoff):
        """问一次，更新状态，返回 (下次问的时间, 新的限流退避秒数)。方便单独测。"""
        now = time.time()
        self._last_fetch = now
        try:
            snap = self.fetcher.fetch()
        except QuotaError as err:
            self.quota_error = err.text
            self.error_kind = err.kind if err.kind in ERROR_KINDS else "expired"
            if err.kind == "rate":
                backoff = next_backoff(backoff, err.retry_after)
                return now + backoff, backoff
            wait = 90 if err.kind == "net" else 120
            return self._next_due(self.quota, wait, now), backoff
        except Exception as err:
            self.quota_error = f"额度数据出错了：{err.__class__.__name__}"
            self.error_kind = "server"
            return self._next_due(self.quota, 120, now), backoff
        self.quota_error = ""
        self.error_kind = ""
        five = next((w for w in snap["windows"] if w["key"] == "five_hour"), None)
        if five:
            self.history.append((snap["fetched_at"], five["used"], five.get("resets_at") or 0))
        snap["history"] = [list(h) for h in list(self.history)[-60:]]
        week = next((w for w in snap["windows"] if w["key"] == "seven_day"), None)
        if five or week:
            self.long_history.add(snap["fetched_at"], five["used"] if five else None,
                                  week["used"] if week else None, (week or {}).get("resets_at") or 0)
        old = self.quota or {}
        if snap.get("source") != "cli" and old.get("signin_warning"):
            snap["signin_warning"] = old["signin_warning"]   # 接口不报这个，沿用命令行上次说的
        if not snap.get("money") and old.get("money") and snap.get("source") == "cli":
            # 命令行兜底拿不到附加额度这些，沿用上次的
            for k in ("money", "extra", "breakdown", "plan"):
                snap[k] = old.get(k) or snap.get(k)
        self.quota = snap
        save_json(data_path("quota.json"), snap)
        self._set_window_starts(snap)
        return self._next_due(snap), QUOTA_INTERVAL_S

    def _quota_loop(self):
        backoff = QUOTA_INTERVAL_S
        while not self._stop:
            self._qwake.clear()
            wait = self._qdue - time.time()
            if wait > 0:
                self._qwake.wait(min(wait, 60))
                continue
            if not self.fetch_enabled:
                self._qdue = time.time() + 30
                continue
            self._qdue, backoff = self._quota_once(backoff)
            self.quota_changed.emit()

    # ---------------- 后台：本机记录 ----------------

    def _next_task_at(self):
        with self._tlock:
            return min((t[0] for t in self._tasks), default=None)

    def _run_tasks(self):
        now = time.time()
        with self._tlock:
            due = [t for t in self._tasks if t[0] <= now]
            self._tasks = [t for t in self._tasks if t[0] > now]
        for _, kind, sid, path, seconds in due:
            try:
                self.scanner.scan_session(path)
            except Exception:
                pass
            cur = list(self.scanner.sess.get(sid) or [0, 0.0]) + [self.scanner.out_tok.get(sid, 0)]
            if kind == "mark":
                self.scanner.marks[sid] = cur
                continue
            base = self.scanner.marks.get(sid)
            self.scanner.marks[sid] = cur
            if base is not None:
                out = cur[2] - base[2] if len(base) > 2 else 0
                self.turn_cost.emit(sid, {"tokens": cur[0] - base[0], "cost": cur[1] - base[1],
                                          "seconds": seconds, "out": out,
                                          "ctx": dict(self.scanner.ctx.get(sid) or {})})
        return bool(due)

    def _scan_loop(self):
        next_scan = 0.0
        last_save = time.time()
        dirty = False
        while not self._stop:
            self._swake.clear()
            ran = False
            changed = False
            try:
                ran = self._run_tasks()
            except Exception:
                pass
            if time.time() >= next_scan:
                try:
                    changed = self.scanner.scan_all()
                except Exception:
                    changed = False
                next_scan = time.time() + SCAN_INTERVAL_S
            # 就算没有新记录，隔几分钟也重算一次：过了零点"今天"要清零，额度窗口也会往前挪
            aged = time.time() - ((self.local or {}).get("at") or 0) > 300
            if changed or ran or self._recompute or not self.local or aged:
                self._recompute = False
                try:
                    self.local = self.scanner.build_snapshot()
                    self._learn()
                except Exception:
                    pass
                self.local_changed.emit()
            dirty = dirty or changed or ran
            if dirty and time.time() - last_save > 60:
                self.scanner.save()
                last_save = time.time()
                dirty = False
            wake = next_scan
            nt = self._next_task_at()
            if nt is not None:
                wake = min(wake, nt)
            self._swake.wait(max(0.05, min(SCAN_INTERVAL_S, wake - time.time())))
        try:
            self.scanner.save()
        except Exception:
            pass
