# -*- coding: utf-8 -*-
"""额度来源插件：每个提供方（Claude、Codex、DeepSeek、自定义接口……）一个模块，对外长得一样。

每个提供方给出一份"状态"（见 Provider.state），里面是若干个额度窗口：

    {"key", "label",
     "used": 已用百分比或 None,          # 按百分比计的额度（5 小时、本周……）
     "balance": 余额或 None, "unit": "CNY" / "USD" / "%" / 自定义单位,
     "resets_at": 重置时间（Unix 秒）或 None,
     "frac": 0~1 剩下的比例（画小血条、定颜色用），"detail": 一句补充说明}

再加上 fetched_at（数据什么时候拿到的）和 error（拿不到时的短原因，比如"需要登录""登录过期""密钥不对"）。
拿不到数据时 windows 是空的，界面显示灰色和原因，不拿旧数字冒充。

要加新的提供方（OpenRouter、Kimi、智谱……）：在这个文件夹里新建一个模块，写一个 Provider 子类，
用 @register("名字") 登记一个工厂函数，再在 providers/__init__.py 末尾的 import 里加上它。主程序
只认这个登记表，不写死有哪些提供方。
"""

import json
import threading
import time
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, Signal

# 拿不到数据的原因：界面上按这个显示灰色格子里的那句话
REASONS = {
    "login": "需要登录",
    "expired": "登录过期",
    "key": "密钥不对",
    "nokey": "还没填密钥",
    "net": "网络问题",
    "rate": "被限流",
    "server": "接口出错",
    "parse": "读不出数字",
    "stale": "数据太旧",
    "off": "没开",
    "wait": "等数据",
    "empty": "余额不足",
}

REGISTRY = {}          # 种类 -> 工厂函数 (ctx, conf) -> Provider


def register(kind):
    def deco(factory):
        REGISTRY[kind] = factory
        return factory
    return deco


class ProviderError(Exception):
    def __init__(self, kind, text=""):
        super().__init__(text or REASONS.get(kind, kind))
        self.kind = kind
        self.text = text or REASONS.get(kind, kind)


def frac_of(win):
    """一个窗口还剩多少（0~1），算不出来返回 None。"""
    if win.get("frac") is not None:
        return max(0.0, min(1.0, float(win["frac"])))
    if win.get("used") is not None:
        return max(0.0, min(1.0, (100.0 - float(win["used"])) / 100.0))
    return None


def level_of(frac):
    """剩下的比例 -> 颜色档：good（绿）/ warn（黄）/ bad（红）。"""
    if frac is None:
        return "none"
    if frac > 0.5:
        return "good"
    if frac > 0.2:
        return "warn"
    return "bad"


def fmt_amount(value, unit):
    unit = unit or ""
    if unit.upper() == "CNY":
        return f"¥{value:,.2f}"
    if unit.upper() == "USD":
        return f"${value:,.2f}"
    if unit == "%":
        return f"{value:.0f}%"
    text = f"{value:,.2f}".rstrip("0").rstrip(".") if abs(value) < 1e6 else f"{value:,.0f}"
    return f"{text} {unit}".strip()


def win_value_text(win):
    """格子里的主数字：百分比的显示"剩 xx%"，余额显示金额。"""
    if win.get("balance") is not None:
        return fmt_amount(float(win["balance"]), win.get("unit"))
    if win.get("used") is not None:
        return f"剩 {max(0.0, 100.0 - float(win['used'])):.0f}%"
    return "?"


class Provider(QObject):
    """所有提供方的基类。子类至少实现 snapshot()；需要联网的用 PollingProvider。"""

    changed = Signal()
    alert = Signal(str)            # 要提醒用户的话（比如余额低了）

    kind = ""
    icon = "•"                     # 顶部额度条格子左边的小图标（一个字符）
    panel = "providers"            # 点格子打开面板的哪一页：claude / codex / providers

    def __init__(self, pid, name):
        super().__init__()
        self.pid = pid
        self.name = name

    # 子类实现：返回 (windows, fetched_at, error_kind, error_text)
    def snapshot(self, now):
        return [], None, "wait", ""

    def state(self, now=None):
        now = time.time() if now is None else now
        try:
            wins, fetched_at, kind, text = self.snapshot(now)
        except Exception as err:            # 插件出错不能把主程序带崩
            wins, fetched_at, kind, text = [], None, "server", f"{err.__class__.__name__}"
        wins = [dict(w) for w in wins or []]
        for w in wins:
            w.setdefault("label", "")
            w["frac"] = frac_of(w)
            w["level"] = level_of(w["frac"])
        return {"id": self.pid, "name": self.name, "icon": self.icon, "kind": self.kind,
                "panel": self.panel, "windows": wins, "fetched_at": fetched_at,
                "age": (now - fetched_at) if fetched_at else None,
                "error": REASONS.get(kind, kind) if kind and not wins else "",
                "error_kind": kind if not wins else "", "error_text": text or "",
                "ok": bool(wins)}

    def refresh(self, force=False):
        pass

    def start(self):
        pass

    def stop(self):
        pass


def http_json(url, headers=None, timeout=15, opener=None):
    """GET 一个 JSON 接口。HTTP 错误按种类抛 ProviderError；请求头里的密钥不进任何日志和错误信息。"""
    opener = opener or urllib.request.urlopen
    req = urllib.request.Request(url, headers=dict(headers or {}, Accept="application/json"))
    try:
        with opener(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as err:
        if err.code in (401, 403):
            raise ProviderError("key", f"接口说密钥不对（{err.code}）")
        if err.code == 402:
            raise ProviderError("empty", "接口说余额不足（402）")
        if err.code == 429:
            raise ProviderError("rate", "问得太勤被限流了")
        raise ProviderError("server", f"接口返回了 {err.code}")
    except (urllib.error.URLError, OSError):
        raise ProviderError("net", "连不上接口，看看网络")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ProviderError("parse", "接口返回的不是 JSON")


class PollingProvider(Provider):
    """定时在后台线程里问一次接口的提供方。子类实现 fetch() -> 窗口列表，出错抛 ProviderError。"""

    INTERVAL_S = 600
    RETRY_S = 120
    MIN_GAP_S = 30
    STALE_S = 1800          # 超过半小时没拿到新数据，就不显示旧数字（和 Claude 一样）

    def __init__(self, pid, name):
        super().__init__(pid, name)
        self.windows = []
        self.fetched_at = None
        self.error_kind = "wait"
        self.error_text = ""
        self._last_try = 0.0
        self._due = 0.0
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._lock = threading.Lock()

    def fetch(self):
        raise ProviderError("server", "没实现")

    def poll_once(self, now=None):
        """问一次，更新自己的状态。返回下次该问的时间。方便单独测。"""
        now = time.time() if now is None else now
        self._last_try = now
        try:
            wins = self.fetch()
        except ProviderError as err:
            with self._lock:
                self.error_kind, self.error_text = err.kind, err.text
                if err.kind in ("key", "nokey", "parse"):
                    self.windows = []           # 密钥不对 / 读不出数字：旧数字不能再信
            self._after(wins=None, err=err)
            self.changed.emit()
            return now + (self.INTERVAL_S if err.kind in ("key", "nokey") else self.RETRY_S)
        except Exception as err:
            with self._lock:
                self.error_kind, self.error_text = "server", err.__class__.__name__
            self.changed.emit()
            return now + self.RETRY_S
        with self._lock:
            self.windows = list(wins or [])
            self.fetched_at = now
            self.error_kind, self.error_text = ("parse", "没读到数字") if not wins else ("", "")
        self._after(wins=wins, err=None)
        self.changed.emit()
        return now + self.INTERVAL_S

    def _after(self, wins, err):
        """子类可以在每次问完后做点事（比如余额低了提醒）。"""

    def snapshot(self, now):
        with self._lock:
            wins = list(self.windows)
            fetched, kind, text = self.fetched_at, self.error_kind, self.error_text
        if wins and fetched and now - fetched > self.STALE_S:
            return [], fetched, kind or "stale", text or "太久没拿到新数据"
        if kind and kind not in ("net", "rate", "server"):
            return [], fetched, kind, text
        return wins, fetched, (kind or ("wait" if not wins else "")), text

    def refresh(self, force=False):
        if force:
            self._due = 0.0
        self._wake.set()

    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name=f"provider-{self.pid}")
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def _loop(self):
        while not self._stop.is_set():
            now = time.time()
            if now >= self._due and now - self._last_try >= self.MIN_GAP_S:
                self._due = self.poll_once(now)
                continue
            self._wake.wait(max(1.0, min(60.0, max(self._due - now, self.MIN_GAP_S - (now - self._last_try)))))
            self._wake.clear()


class Context:
    """建提供方时用到的东西：Claude 的 UsageHub、Codex 的 CodexMonitor、设置、密钥库。"""

    def __init__(self, hub=None, codex=None, settings=None, secrets=None):
        self.hub = hub
        self.codex = codex
        self.settings = settings
        self.secrets = secrets


def provider_configs(settings):
    """设置里记着的提供方列表：[{"id", "kind", "name", ...}]。内置的 Claude、Codex 总在。"""
    raw = settings.value("providers", "") if settings is not None else ""
    try:
        conf = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        conf = []
    conf = [c for c in conf if isinstance(c, dict) and c.get("id") and c.get("kind") in REGISTRY]
    ids = {c["id"] for c in conf}
    for kind in ("claude", "codex"):
        if kind not in ids:
            conf.insert(0 if kind == "claude" else 1, {"id": kind, "kind": kind})
    return conf


def save_provider_configs(settings, conf):
    settings.setValue("providers", json.dumps(conf, ensure_ascii=False))


def build(ctx, conf=None):
    """按设置建出所有提供方，返回 {id: Provider}，顺序就是设置里的顺序。"""
    conf = provider_configs(ctx.settings) if conf is None else conf
    out = {}
    for c in conf:
        factory = REGISTRY.get(c.get("kind"))
        if factory is None or c["id"] in out:
            continue
        try:
            p = factory(ctx, c)
        except Exception:
            p = None
        if p is not None:
            out[c["id"]] = p
    return out


from . import claude, codex, deepseek, custom  # noqa: E402,F401  登记内置的提供方
