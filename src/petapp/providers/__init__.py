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

from ..common import make_url_opener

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
    "offline": "未运行",
    "verify": "需验证账号",
    "migrated": "已迁移",
}

REGISTRY = {}          # 种类 -> 工厂函数 (ctx, conf) -> Provider
RATE_BACKOFF_MAX_S = 1800
DEFAULT_LOW_PCT = 20.0


def register(kind):
    def deco(factory):
        REGISTRY[kind] = factory
        return factory
    return deco


class ProviderError(Exception):
    def __init__(self, kind, text="", retry_after=None):
        super().__init__(text or REASONS.get(kind, kind))
        self.kind = kind
        self.text = text or REASONS.get(kind, kind)
        self.retry_after = retry_after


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


class QuotaAlertTracker:
    """通用百分比额度提醒（低额度提醒一次 + 恢复/回满 100% 提醒，首次读数静默建立基准）。"""

    def __init__(self, low_pct=DEFAULT_LOW_PCT, refill_alerts=True):
        self.low_pct = max(0.0, float(low_pct))
        self.refill_alerts = bool(refill_alerts)
        self._state = {}       # window_key -> {"remain": float, "warned": bool}

    def configure(self, low_pct=None, refill_alerts=None):
        if low_pct is not None:
            new_low = max(0.0, float(low_pct))
            if new_low != self.low_pct:
                self.low_pct = new_low
                for st in self._state.values():
                    st["warned"] = False
        if refill_alerts is not None:
            self.refill_alerts = bool(refill_alerts)

    def evaluate(self, provider_name, windows):
        """检查最新窗口列表，返回本次需要提醒的文案列表。"""
        msgs = []
        active_keys = set()
        for w in windows or []:
            if w.get("balance") is not None or w.get("used") is None or w.get("after_reset"):
                continue
            key = str(w.get("key") or w.get("label") or "")
            if not key:
                continue
            active_keys.add(key)
            remain = max(0.0, min(100.0, 100.0 - float(w["used"])))
            label = w.get("label") or key
            prev = self._state.get(key)
            if prev is None:
                # 首次读数只建立基准，不弹提醒（避免刚启动就刷屏）
                self._state[key] = {"remain": remain, "warned": self.low_pct > 0 and remain <= self.low_pct}
                continue
            prev_rem = prev["remain"]
            warned = prev["warned"]
            if self.refill_alerts and remain >= 99.5 and prev_rem < 95.0:
                prev["warned"] = False
                prev["remain"] = remain
                msgs.append(f"{provider_name} {label} 已回满 100%！")
                continue
            if self.low_pct > 0 and remain <= self.low_pct:
                if not warned:
                    prev["warned"] = True
                    if remain <= 0.5:
                        msgs.append(f"{provider_name} {label} 额度用完了")
                    else:
                        msgs.append(f"{provider_name} {label} 只剩 {remain:.0f}% 了")
            elif warned and remain >= self.low_pct + 5.0:
                prev["warned"] = False
                if self.refill_alerts:
                    msgs.append(f"{provider_name} {label} 额度已恢复到 {remain:.0f}%")
            prev["remain"] = remain
        for stale_key in list(self._state):
            if stale_key not in active_keys:
                del self._state[stale_key]
        return msgs


class Provider(QObject):
    """所有提供方的基类。子类至少实现 snapshot()；需要联网的用 PollingProvider。"""

    changed = Signal()
    alert = Signal(str)            # 要提醒用户的话（比如余额低了 / 回满了）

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


def _retry_after(err):
    try:
        val = err.headers.get("Retry-After") if err.headers else None
        return float(val) if val else None
    except (TypeError, ValueError):
        return None


def http_json(url, headers=None, timeout=15, opener=None, method=None, data=None, proxy=None):
    """请求一个 JSON 接口（支持 GET / POST 与可选代理）。密钥不进任何日志和错误信息。"""
    call = opener or make_url_opener(proxy=proxy)
    hdrs = dict(headers or {})
    hdrs.setdefault("Accept", "application/json")
    body = None
    if data is not None:
        if isinstance(data, (dict, list)):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            if not any(k.lower() == "content-type" for k in hdrs):
                hdrs["Content-Type"] = "application/json"
        elif isinstance(data, str):
            body = data.encode("utf-8")
            if not any(k.lower() == "content-type" for k in hdrs):
                hdrs["Content-Type"] = "application/json"
        else:
            body = bytes(data)
    verb = (method or ("POST" if body is not None else "GET")).upper()
    req = urllib.request.Request(url, data=body, headers=hdrs, method=verb)
    try:
        with call(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as err:
        if err.code in (401, 403):
            raise ProviderError("key", f"接口说密钥不对（{err.code}）")
        if err.code == 402:
            raise ProviderError("empty", "接口说余额不足（402）")
        if err.code == 429:
            raise ProviderError("rate", "问得太勤被限流了", retry_after=_retry_after(err))
        raise ProviderError("server", f"接口返回了 {err.code}")
    except (urllib.error.URLError, OSError):
        raise ProviderError("net", "连不上接口，看看网络或代理")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ProviderError("parse", "接口返回的不是 JSON")


def _bool_setting(val, default=True):
    if val is None:
        return default
    if isinstance(val, str):
        return val.lower() in ("1", "true", "yes")
    return bool(val)


def clean_api_key(raw):
    """清理用户粘贴的 API Key：去除空白/换行、首尾引号，以及误复制的 Authorization:/Bearer 前缀。"""
    s = str(raw or "").strip().strip('"').strip("'").strip()
    if s.lower().startswith("authorization:"):
        s = s.split(":", 1)[1].strip()
    if s.lower().startswith("bearer "):
        s = s[7:].strip()
    return "".join(s.split())


def mask_api_key(key):
    """生成可安全显示在界面的脱敏密钥预览（如 sk-ab…89ef），绝不暴露完整明文。"""
    s = clean_api_key(key)
    if not s:
        return ""
    if len(s) <= 8:
        return (s[:2] + "…" + s[-2:]) if len(s) >= 4 else "••••"
    return f"{s[:5]}…{s[-4:]}"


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
        self._backoff = self.INTERVAL_S
        self._force_seq = 0
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self.alert_tracker = QuotaAlertTracker()

    def apply_alert_settings(self, settings):
        if settings is None:
            return
        try:
            low = float(settings.value("quota_alert_low_pct", DEFAULT_LOW_PCT))
        except (TypeError, ValueError):
            low = DEFAULT_LOW_PCT
        refill = _bool_setting(settings.value("quota_refill_alerts", True), True)
        self.alert_tracker.configure(low_pct=low, refill_alerts=refill)

    def fetch(self):
        raise ProviderError("server", "没实现")

    def _next_due(self, wins, base, now):
        due = now + base
        for w in wins or []:
            reset = w.get("resets_at")
            if reset and now < reset + 20 < due:
                due = reset + 20
        return due

    def poll_once(self, now=None):
        """问一次，更新自己的状态。返回下次该问的时间。方便单独测。"""
        now = time.time() if now is None else now
        self._last_try = now
        try:
            wins = self.fetch()
        except ProviderError as err:
            with self._lock:
                self.error_kind, self.error_text = err.kind, err.text
                if err.kind in ("key", "nokey", "parse", "login", "expired", "verify"):
                    self.windows = []           # 凭据不对 / 读不出数字：旧数字不能再信
            self._after(wins=None, err=err)
            self.changed.emit()
            if err.kind == "rate":
                wait = max(self._backoff, float(err.retry_after or 0))
                self._backoff = min(RATE_BACKOFF_MAX_S, max(self.RETRY_S, wait * 2))
                return now + min(RATE_BACKOFF_MAX_S, max(self.RETRY_S, wait))
            return now + (self.INTERVAL_S if err.kind in ("key", "nokey", "login", "verify") else self.RETRY_S)
        except Exception as err:
            with self._lock:
                self.error_kind, self.error_text = "server", err.__class__.__name__
            self.changed.emit()
            return now + self.RETRY_S
        self._backoff = self.INTERVAL_S
        with self._lock:
            self.windows = list(wins or [])
            self.fetched_at = now
            self.error_kind, self.error_text = ("parse", "没读到数字") if not wins else ("", "")
        for msg in self.alert_tracker.evaluate(self.name, wins):
            self.alert.emit(msg)
        self._after(wins=wins, err=None)
        self.changed.emit()
        return self._next_due(wins, self.INTERVAL_S, now)

    def _after(self, wins, err):
        """子类可以在每次问完后做点事（比如余额低了提醒）。"""

    def snapshot(self, now):
        with self._lock:
            wins = [dict(w) for w in self.windows]
            fetched, kind, text = self.fetched_at, self.error_kind, self.error_text
        if wins and fetched and now - fetched > self.STALE_S:
            return [], fetched, kind or "stale", text or "太久没拿到新数据"
        if kind and kind not in ("net", "rate", "server", "offline"):
            return [], fetched, kind, text
        for w in wins:
            reset = w.get("resets_at")
            if reset and reset < now and w.get("used") is not None:
                w["used"] = 0.0
                w["after_reset"] = True
                w["resets_at"] = None
                w["detail"] = "已重置，等刷新"
        return wins, fetched, (kind or ("wait" if not wins else "")), text

    def refresh(self, force=False):
        if force:
            with self._lock:
                self._force_seq += 1
                self._due = 0.0
                self._last_try = 0.0
                self._backoff = self.INTERVAL_S
                if self.error_kind in ("key", "nokey", "login", "expired", "verify", "parse"):
                    self.error_kind = "wait"
                    self.error_text = "正在验证…"
            self.changed.emit()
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
            self._wake.clear()
            now = time.time()
            with self._lock:
                due = self._due
                last_try = self._last_try
                seq = self._force_seq
            if now >= due and now - last_try >= self.MIN_GAP_S:
                next_due = self.poll_once(now)
                with self._lock:
                    if self._force_seq == seq:
                        self._due = next_due
                    else:
                        self._due = 0.0
                        self._last_try = 0.0
                continue
            wait_s = max(0.2, min(60.0, max(due - now, self.MIN_GAP_S - (now - last_try))))
            self._wake.wait(wait_s)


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


from . import claude, codex, antigravity, deepseek, copilot, custom  # noqa: E402,F401  登记内置的提供方
