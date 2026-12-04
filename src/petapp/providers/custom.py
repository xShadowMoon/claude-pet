# -*- coding: utf-8 -*-
"""自定义接口：填一个网址、几行请求头和一个 JSON 路径（比如 data.balance），就能把那个数字放到额度条上。

网址和请求头里常有密钥，所以整份接口设置存在密钥库里（凭据管理器 / data/），设置里只记名字、路径和单位。
"""

import re

from . import PollingProvider, ProviderError, clean_api_key, http_json, register

MODES = {"balance": "余额", "used": "已用百分比", "remaining": "剩余百分比"}
METHODS = ("GET", "POST")
_PLACEHOLDER_KEYS = {"sk-...", "sk-or-...", "你的访问令牌", "..."}

PRESETS = (
    ("custom", "自定义空白模板", {}),
    ("openrouter", "OpenRouter 余额", {
        "name": "OpenRouter",
        "method": "GET",
        "url": "https://openrouter.ai/api/v1/credits",
        "headers": "Authorization: Bearer sk-or-...",
        "body": "",
        "path": "data.total_credits",
        "unit": "USD",
        "mode": "balance",
        "reset_path": "",
        "full": 50.0,
    }),
    ("newapi", "NewAPI / OneAPI 余额", {
        "name": "中转站",
        "method": "GET",
        "url": "https://你的中转站域名/api/user/self",
        "headers": "Authorization: Bearer 你的访问令牌",
        "body": "",
        "path": "data.quota",
        "unit": "",
        "mode": "balance",
        "reset_path": "",
        "full": 0.0,
    }),
    ("siliconflow", "硅基流动余额", {
        "name": "硅基流动",
        "method": "GET",
        "url": "https://api.siliconflow.cn/v1/user/info",
        "headers": "Authorization: Bearer sk-...",
        "body": "",
        "path": "data.totalBalance",
        "unit": "CNY",
        "mode": "balance",
        "reset_path": "",
        "full": 100.0,
    }),
    ("kimi", "Moonshot / Kimi 余额", {
        "name": "Kimi",
        "method": "GET",
        "url": "https://api.moonshot.cn/v1/users/me/balance",
        "headers": "Authorization: Bearer sk-...",
        "body": "",
        "path": "data.available_balance",
        "unit": "CNY",
        "mode": "balance",
        "reset_path": "",
        "full": 100.0,
    }),
    ("relay_grants", "通用 OpenAI 中转余额", {
        "name": "API 中转",
        "method": "GET",
        "url": "https://你的中转站域名/v1/dashboard/billing/credit_grants",
        "headers": "Authorization: Bearer sk-...",
        "body": "",
        "path": "total_available",
        "unit": "USD",
        "mode": "balance",
        "reset_path": "",
        "full": 50.0,
    }),
    ("zhipu", "智谱 GLM 余额", {
        "name": "智谱 GLM",
        "method": "GET",
        "url": "https://open.bigmodel.cn/api/paas/v4/billing/balance",
        "headers": "Authorization: Bearer sk-...",
        "body": "",
        "path": "data.balance",
        "unit": "CNY",
        "mode": "balance",
        "reset_path": "",
        "full": 100.0,
    }),
    ("minimax", "MiniMax 余额", {
        "name": "MiniMax",
        "method": "GET",
        "url": "https://api.minimax.chat/v1/user/balance",
        "headers": "Authorization: Bearer sk-...",
        "body": "",
        "path": "data.balance",
        "unit": "CNY",
        "mode": "balance",
        "reset_path": "",
        "full": 100.0,
    }),
)


def json_path(data, path):
    """按 "data.balance"、"data.items[0].left"、"data.items.0.left" 取值；取不到抛 ProviderError。"""
    cur = data
    parts = [p for p in re.split(r"\.|\[(\d+)\]", str(path or "").strip()) if p not in (None, "")]
    if not parts:
        raise ProviderError("parse", "JSON 路径是空的")
    for part in parts:
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                raise ProviderError("parse", f"JSON 路径里的 {part} 找不到")
        elif isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            raise ProviderError("parse", f"JSON 路径里的 {part} 找不到")
    return cur


def to_number(value):
    if isinstance(value, bool):
        raise ProviderError("parse", "路径指到的不是数字")
    try:
        return float(str(value).replace(",", "").strip().lstrip("$¥￥"))
    except (TypeError, ValueError):
        raise ProviderError("parse", "路径指到的不是数字")


def parse_headers(text):
    """"名字: 值" 一行一个 -> dict。"""
    out = {}
    for line in str(text or "").splitlines():
        name, sep, val = line.partition(":")
        if sep and name.strip():
            out[name.strip()] = val.strip()
    return out


def format_headers(headers):
    return "\n".join(f"{k}: {v}" for k, v in (headers or {}).items())


def extract_bearer_key(headers):
    """从请求头字典或文本里提取真实 Bearer 密钥（忽略预设占位符）。"""
    hdrs = parse_headers(headers) if isinstance(headers, str) else dict(headers or {})
    for k, v in hdrs.items():
        if k.lower() == "authorization":
            token = clean_api_key(v)
            if token and token not in _PLACEHOLDER_KEYS and not token.endswith("..."):
                return token
    return ""


def apply_bearer_key(headers, raw_key):
    """将用户单独输入的 API Key 写入请求头的 Authorization: Bearer 项（保留其它头）。"""
    hdrs = parse_headers(headers) if isinstance(headers, str) else dict(headers or {})
    key = clean_api_key(raw_key)
    if not key:
        return hdrs
    auth_key = next((k for k in hdrs if k.lower() == "authorization"), "Authorization")
    hdrs[auth_key] = f"Bearer {key}"
    return hdrs


def fetch_custom_window(url, headers, path, mode="balance", unit="", reset_path="",
                        full=0.0, method="GET", body="", opener=None):
    """执行一次自定义接口拉取并返回标准窗口 dict。供 CustomProvider 和界面测试复用。"""
    url = str(url or "").strip()
    if not url:
        raise ProviderError("nokey", "还没填接口网址")
    if not url.lower().startswith(("https://", "http://")):
        raise ProviderError("parse", "网址要以 https:// 开头")
    verb = str(method or "GET").upper()
    if verb not in METHODS:
        verb = "GET"
    payload = None
    if verb == "POST":
        raw_body = str(body or "").strip()
        payload = raw_body if raw_body else "{}"
    data = http_json(url, headers, opener=opener, method=verb, data=payload)
    val = to_number(json_path(data, path))
    mode = mode if mode in MODES else "balance"
    win = {"key": "value", "label": {"balance": "余额", "used": "已用", "remaining": "剩余"}[mode],
           "unit": unit}
    if mode == "used":
        win["used"] = max(0.0, min(100.0, val))
        win["unit"] = "%"
    elif mode == "remaining":
        win["used"] = max(0.0, min(100.0, 100.0 - val))
        win["unit"] = "%"
    else:
        full_val = float(full or 0)
        win["balance"] = val
        win["frac"] = max(0.0, min(1.0, val / full_val)) if full_val > 0 else (1.0 if val > 0 else 0.0)
    if reset_path:
        try:
            from ..common import parse_iso
            raw = json_path(data, reset_path)
            win["resets_at"] = float(raw) if isinstance(raw, (int, float)) else parse_iso(str(raw))
            if win["resets_at"] and win["resets_at"] > 1e11:
                win["resets_at"] /= 1000.0
        except ProviderError:
            pass
    return win


class CustomProvider(PollingProvider):
    kind = "custom"
    icon = "▣"
    panel = "providers"

    def __init__(self, pid, name, secrets, path="", unit="", mode="balance", reset_path="",
                 full=0.0, method="GET", opener=None):
        super().__init__(pid, name)
        self.secrets = secrets
        self.path = path
        self.unit = unit
        self.mode = mode if mode in MODES else "balance"
        self.reset_path = reset_path
        self.full = float(full or 0)
        self.method = str(method or "GET").upper()
        self.opener = opener

    def endpoint(self):
        conf = self.secrets.get_json("custom_" + self.pid, {}) if self.secrets is not None else {}
        conf = conf or {}
        return conf.get("url") or "", conf.get("headers") or {}, conf.get("body") or ""

    def fetch(self):
        url, headers, body = self.endpoint()
        win = fetch_custom_window(
            url, headers, self.path, mode=self.mode, unit=self.unit,
            reset_path=self.reset_path, full=self.full, method=self.method,
            body=body, opener=self.opener,
        )
        return [win]


@register("custom")
def make(ctx, conf):
    p = CustomProvider(
        conf["id"], conf.get("name") or "自定义", ctx.secrets, conf.get("path", ""),
        conf.get("unit", ""), conf.get("mode", "balance"), conf.get("reset_path", ""),
        conf.get("full", 0), conf.get("method", "GET"),
    )
    if ctx.settings is not None:
        p.apply_alert_settings(ctx.settings)
    return p
